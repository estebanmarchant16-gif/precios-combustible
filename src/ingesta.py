"""
Ingesta de precios de combustible por estación de servicio en Chile.

Qué hace este script:
  1. Intenta descargar las estaciones desde la API OFICIAL de la CNE
     (api.cne.cl, versión 4). Esa API pide iniciar sesión con correo y
     contraseña, que se leen desde el archivo .env.
  2. Si la CNE falla (sin credenciales, error de login, caída, etc.), usa
     como RESPALDO la API pública de Bencina en Línea, que no pide token.
  3. Revisa que la respuesta sea válida (JSON con una lista de estaciones).
  4. Guarda la respuesta CRUDA, sin modificarla, en data/raw/, comprimida
     con gzip (pesa unas 15 veces menos). El nombre del archivo dice de qué
     fuente vino y la fecha/hora en UTC, por ejemplo:
         estaciones_cne_2026-12-17_0145.json.gz
         estaciones_bencinaenlinea_2026-12-17_0145.json.gz

¿Por qué guardar la respuesta cruda y no las filas ya limpias?
  Si más adelante el normalizador tiene un error, se puede volver a procesar
  todo el histórico desde estos archivos. Si solo guardáramos los datos
  limpios, ese error sería permanente.

Configuración (archivo .env en la raíz del repo, NUNCA se sube a GitHub):
    CNE_EMAIL=tu_correo@ejemplo.cl
    CNE_PASSWORD=tu_contraseña

Uso:
    python src/ingesta.py
"""

import gzip
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

# --- Configuración -----------------------------------------------------------

# Raíz del repo: Path(__file__) es este archivo; .parent.parent sube dos niveles.
RAIZ_REPO = Path(__file__).resolve().parent.parent

# Carpeta donde se guardan las respuestas crudas.
CARPETA_RAW = RAIZ_REPO / "data" / "raw"

# API oficial de la CNE: primero login (devuelve un token) y luego estaciones.
URL_CNE_LOGIN = "https://api.cne.cl/api/login"
URL_CNE_ESTACIONES = "https://api.cne.cl/api/v4/estaciones"

# API de respaldo (Bencina en Línea). No necesita token ni parámetros.
URL_BENCINA_EN_LINEA = "https://api.bencinaenlinea.cl/api/busqueda_estacion_filtro"

# Segundos máximos que esperamos a una API antes de rendirnos.
TIMEOUT_SEGUNDOS = 60

# Cuántas veces intentamos cada consulta antes de darla por fallida.
MAX_INTENTOS = 3

# "Accept: application/json" es importante para la CNE: sin él, si el login
# falla, la API redirige (302) a una página web en vez de responder un JSON.
ENCABEZADOS = {
    "User-Agent": "precios-combustible (proyecto personal)",
    "Accept": "application/json",
}


class ErrorDeFuente(Exception):
    """Error al obtener datos de una fuente (para pasar a la siguiente)."""


# --- Utilidades --------------------------------------------------------------


def pedir_con_reintentos(metodo: str, url: str, **kwargs) -> httpx.Response:
    """Hace una consulta HTTP y reintenta con espera exponencial (2 s, 4 s...).

    Si fallan todos los intentos, lanza la última excepción.
    Los errores 401/403 (credenciales malas) no se reintentan: no van a
    arreglarse solos.
    """
    encabezados = kwargs.pop("headers", ENCABEZADOS)
    for intento in range(1, MAX_INTENTOS + 1):
        try:
            respuesta = httpx.request(
                metodo, url, headers=encabezados, timeout=TIMEOUT_SEGUNDOS, **kwargs
            )
            # raise_for_status() lanza un error si el código no es 2xx
            # (por ejemplo 404 o 500), así no guardamos una página de error.
            respuesta.raise_for_status()
            return respuesta
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (401, 403):
                raise
            ultimo_error = error
        except httpx.HTTPError as error:
            ultimo_error = error

        # Ojo: imprimimos solo el tipo de error y la URL, nunca la contraseña.
        print(f"  Intento {intento}/{MAX_INTENTOS} falló: {ultimo_error}")
        if intento == MAX_INTENTOS:
            raise ultimo_error
        espera = 2**intento
        print(f"  Reintentando en {espera} s...")
        time.sleep(espera)

    # Nunca se llega acá, pero deja contento al lector (y al type checker).
    raise RuntimeError("No se pudo completar la consulta")


def extraer_estaciones(contenido: bytes) -> list:
    """Devuelve la lista de estaciones de una respuesta JSON.

    Acepta dos formas: una lista directa [...] o un objeto {"data": [...]}.
    Lanza ValueError si el contenido no calza con ninguna.
    Solo valida la forma general: la limpieza le corresponde al normalizador.
    """
    datos = json.loads(contenido)  # Falla si no es JSON válido.

    if isinstance(datos, dict) and "data" in datos:
        datos = datos["data"]
    elif isinstance(datos, dict) and "status" in datos:
        # Ojo: la CNE responde código 200 aunque el token sea inválido,
        # con un JSON tipo {"status": "Authorization Token not found"}.
        raise ValueError(f"La API respondió un aviso en vez de datos: {datos['status']}")

    if not isinstance(datos, list) or len(datos) == 0:
        raise ValueError("La respuesta no trae una lista de estaciones (o viene vacía)")

    return datos


# --- Fuente 1: API oficial de la CNE -----------------------------------------


def descargar_cne() -> bytes:
    """Inicia sesión en la CNE y descarga las estaciones (API v4)."""
    email = os.getenv("CNE_EMAIL")
    password = os.getenv("CNE_PASSWORD")
    if not email or not password:
        raise ErrorDeFuente("Faltan CNE_EMAIL y/o CNE_PASSWORD en el archivo .env")

    # 1) Login: se envía como formulario (application/x-www-form-urlencoded).
    try:
        respuesta = pedir_con_reintentos(
            "POST", URL_CNE_LOGIN, data={"email": email, "password": password}
        )
    except httpx.HTTPError as error:
        raise ErrorDeFuente(f"Falló el login en la CNE: {error}") from error

    token = respuesta.json().get("token")
    if not token:
        raise ErrorDeFuente("El login de la CNE no devolvió un token")

    # 2) Estaciones: el token va en el encabezado Authorization.
    #    El token se guarda solo en memoria; nunca se imprime ni se escribe.
    encabezados = {**ENCABEZADOS, "Authorization": f"Bearer {token}"}
    try:
        respuesta = pedir_con_reintentos("GET", URL_CNE_ESTACIONES, headers=encabezados)
    except httpx.HTTPError as error:
        raise ErrorDeFuente(f"Falló la descarga de estaciones de la CNE: {error}") from error

    return respuesta.content


# --- Fuente 2 (respaldo): Bencina en Línea ------------------------------------


def descargar_bencina_en_linea() -> bytes:
    """Descarga todas las estaciones desde Bencina en Línea (sin token)."""
    try:
        return pedir_con_reintentos("GET", URL_BENCINA_EN_LINEA).content
    except httpx.HTTPError as error:
        raise ErrorDeFuente(f"Falló Bencina en Línea: {error}") from error


# Fuentes en orden de preferencia: (nombre para el archivo, función).
FUENTES = [
    ("cne", descargar_cne),
    ("bencinaenlinea", descargar_bencina_en_linea),
]


# --- Guardado y programa principal -------------------------------------------


def guardar(contenido: bytes, fuente: str, momento: datetime) -> Path:
    """Guarda los bytes tal cual llegaron (comprimidos con gzip), en un
    archivo con marca de tiempo.

    Se comprime porque GitHub Actions guarda cada descarga en el repo: sin
    comprimir serían ~3 MB por vez; con gzip, ~200 KB. Se puede abrir con
    cualquier descompresor (7-Zip, gzip) o con gzip.open() en Python.

    El nombre usa hora UTC para evitar confusiones con el cambio de horario
    de verano en Chile, e incluye la fuente porque cada API tiene su propio
    formato y el normalizador necesita saber cuál está leyendo.
    """
    CARPETA_RAW.mkdir(parents=True, exist_ok=True)
    ruta = CARPETA_RAW / f"estaciones_{fuente}_{momento:%Y-%m-%d_%H%M}.json.gz"
    # mtime=0 hace que el mismo contenido produzca exactamente el mismo archivo.
    ruta.write_bytes(gzip.compress(contenido, compresslevel=9, mtime=0))
    return ruta


def main() -> int:
    # Carga las variables del archivo .env (si existe) a os.environ.
    load_dotenv(RAIZ_REPO / ".env")
    momento = datetime.now(timezone.utc)

    for nombre, descargar in FUENTES:
        print(f"Consultando fuente '{nombre}' ...")
        try:
            contenido = descargar()
            cantidad = len(extraer_estaciones(contenido))
        except (ErrorDeFuente, ValueError) as error:
            print(f"  No se pudo usar '{nombre}': {error}")
            continue  # Probamos con la siguiente fuente.

        ruta = guardar(contenido, nombre, momento)
        # Mostramos ambos tamaños: el de la respuesta original y el del
        # archivo comprimido que realmente queda en el repo.
        original_kb = len(contenido) / 1024
        comprimido_kb = ruta.stat().st_size / 1024
        print(f"OK: {cantidad} estaciones de '{nombre}' guardadas en {ruta} "
              f"({comprimido_kb:.0f} KB comprimido, {original_kb:.0f} KB original)")
        return 0

    # Terminamos con código distinto de 0 para que GitHub Actions
    # (hito 3) marque la ejecución como fallida y nos avise.
    print("ERROR: ninguna fuente respondió correctamente.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
