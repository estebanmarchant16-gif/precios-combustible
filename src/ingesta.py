"""
Ingesta de precios de combustible desde Bencina en Línea.

Qué hace este script:
  1. Consulta la API pública de Bencina en Línea, que devuelve todas las
     estaciones de servicio de Chile con sus precios actuales.
  2. Revisa que la respuesta sea válida (código HTTP 200, JSON con "data").
  3. Guarda la respuesta CRUDA, sin modificarla, en data/raw/ con la fecha y
     hora en el nombre del archivo.

¿Por qué guardar la respuesta cruda y no las filas ya limpias?
  Si más adelante el normalizador tiene un error, se puede volver a procesar
  todo el histórico desde estos archivos. Si solo guardáramos los datos
  limpios, ese error sería permanente.

Uso:
    python src/ingesta.py
"""

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

# URL de la API. No necesita token ni parámetros: devuelve todas las estaciones.
URL_ESTACIONES = "https://api.bencinaenlinea.cl/api/busqueda_estacion_filtro"

# Carpeta donde se guardan las respuestas crudas.
# Path(__file__) es este archivo; .parent.parent sube a la raíz del repo.
CARPETA_RAW = Path(__file__).resolve().parent.parent / "data" / "raw"

# Segundos máximos que esperamos a la API antes de rendirnos.
TIMEOUT_SEGUNDOS = 30

# Cuántas veces intentamos antes de dar el error por definitivo.
MAX_INTENTOS = 3


def descargar_estaciones() -> bytes:
    """Hace la consulta a la API y devuelve el cuerpo de la respuesta en bytes.

    Si falla, reintenta con espera exponencial (2 s, 4 s, ...). Si fallan
    todos los intentos, lanza la última excepción.
    """
    encabezados = {"User-Agent": "precios-combustible (proyecto personal)"}

    for intento in range(1, MAX_INTENTOS + 1):
        try:
            respuesta = httpx.get(
                URL_ESTACIONES, headers=encabezados, timeout=TIMEOUT_SEGUNDOS
            )
            # raise_for_status() lanza un error si el código no es 2xx
            # (por ejemplo 404 o 500), así no guardamos una página de error.
            respuesta.raise_for_status()
            return respuesta.content
        except httpx.HTTPError as error:
            print(f"Intento {intento}/{MAX_INTENTOS} falló: {error}")
            if intento == MAX_INTENTOS:
                raise
            espera = 2**intento
            print(f"Reintentando en {espera} s...")
            time.sleep(espera)

    # Nunca se llega acá, pero deja contento al lector (y al type checker).
    raise RuntimeError("No se pudo descargar la información")


def validar(contenido: bytes) -> int:
    """Revisa que el contenido sea el JSON esperado y devuelve cuántas
    estaciones trae. Lanza ValueError si algo no calza.

    Solo valida la forma general: la limpieza de datos le corresponde
    al normalizador (hito 2).
    """
    datos = json.loads(contenido)  # Falla si no es JSON válido.

    if not isinstance(datos, dict) or "data" not in datos:
        raise ValueError("La respuesta no tiene la clave 'data'")

    estaciones = datos["data"]
    if not isinstance(estaciones, list) or len(estaciones) == 0:
        raise ValueError("La lista de estaciones viene vacía o no es una lista")

    return len(estaciones)


def guardar(contenido: bytes, momento: datetime) -> Path:
    """Guarda los bytes tal cual llegaron, en un archivo con marca de tiempo.

    El nombre usa hora UTC (por ejemplo estaciones_2026-12-17_0145.json)
    para que no haya confusiones con el cambio de horario de verano en Chile.
    """
    CARPETA_RAW.mkdir(parents=True, exist_ok=True)
    nombre = f"estaciones_{momento:%Y-%m-%d_%H%M}.json"
    ruta = CARPETA_RAW / nombre
    ruta.write_bytes(contenido)
    return ruta


def main() -> int:
    momento = datetime.now(timezone.utc)
    print(f"Consultando {URL_ESTACIONES} ...")

    try:
        contenido = descargar_estaciones()
        cantidad = validar(contenido)
    except (httpx.HTTPError, ValueError) as error:
        # Terminamos con código distinto de 0 para que GitHub Actions
        # (hito 3) marque la ejecución como fallida y nos avise.
        print(f"ERROR: la ingesta falló: {error}", file=sys.stderr)
        return 1

    ruta = guardar(contenido, momento)
    tamano_kb = len(contenido) / 1024
    print(f"OK: {cantidad} estaciones guardadas en {ruta} ({tamano_kb:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
