"""
Normalizador: convierte los archivos crudos de data/raw/ en tablas limpias
dentro de una base SQLite (data/precios.sqlite).

Qué hace:
  1. Lee cada archivo crudo que todavía no se haya procesado, del más
     antiguo al más nuevo.
  2. Detecta de qué fuente viene (CNE v4 o Bencina en Línea) y traduce cada
     estación a un mismo formato común.
  3. Valida cada dato. Lo que no pasa la validación NO se descarta en
     silencio: queda en la tabla `rechazos` con el motivo.
  4. Guarda un precio nuevo solo si cambió respecto del último guardado
     para esa estación + combustible + tipo de atención.

Uso:
    python src/normalizador.py
"""

import gzip
import json
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parent.parent
CARPETA_RAW = RAIZ_REPO / "data" / "raw"
RUTA_BD = RAIZ_REPO / "data" / "precios.sqlite"
RUTA_ESQUEMA = Path(__file__).resolve().parent / "esquema.sql"

# Rangos de precio razonables por unidad. Fuera de esto se considera absurdo.
# Se eligieron mirando la ingesta real de diciembre 2026: los precios por
# litro estaban entre ~1.200 y ~2.000, y aparecían errores como 1, 62,
# 11.495 o 99.999,999. Los gases (GLP, GNC) se cobran por m3 y son más baratos.
RANGO_PRECIO = {
    "$/L": (500, 3000),
    "$/m3": (200, 2000),
}

# Rectángulo que contiene a Chile continental, insular (Isla de Pascua,
# Juan Fernández) y la Antártica no incluida.
LATITUD_MIN, LATITUD_MAX = -56.0, -17.0
LONGITUD_MIN, LONGITUD_MAX = -110.0, -66.0

# Combustibles que conocemos. Las fuentes usan el prefijo "A" (A93, ADI...)
# para la segunda modalidad de atención de la estación; el combustible es
# el mismo, así que lo quitamos y guardamos la atención aparte.
COMBUSTIBLES = {"93", "95", "97", "DI", "KE", "GLP", "GNC"}

# Nombre de archivo esperado: estaciones_<fuente>_AAAA-MM-DD_HHMM.json[.gz]
# (los primeros archivos no tenían la fuente en el nombre ni venían comprimidos).
PATRON_ARCHIVO = re.compile(r"estaciones_(?:(\w+?)_)?(\d{4}-\d{2}-\d{2}_\d{4})\.json(\.gz)?$")


# --- Formato común -----------------------------------------------------------


@dataclass
class Precio:
    combustible: str
    atencion: str
    unidad: str
    precio_texto: object  # tal como vino, para validarlo después
    informado_en: str | None


@dataclass
class Estacion:
    codigo: str
    razon_social: str | None
    marca: str | None
    direccion: str | None
    region: str | None
    comuna: str | None
    latitud: object
    longitud: object
    precios: list[Precio] = field(default_factory=list)


def normalizar_atencion(texto: str | None) -> str:
    """'Asistido' -> 'asistido'; 'AutoServicio'/'Autoservicio' -> 'autoservicio'."""
    texto = (texto or "").strip().lower()
    return "autoservicio" if "auto" in texto else "asistido"


def normalizar_combustible(codigo: str) -> str:
    """'A93' -> '93', 'ADI' -> 'DI', 'GLP' -> 'GLP'."""
    codigo = (codigo or "").strip().upper()
    if codigo not in COMBUSTIBLES and codigo.startswith("A") and codigo[1:] in COMBUSTIBLES:
        return codigo[1:]
    return codigo


# --- Lectores por fuente -----------------------------------------------------


def leer_cne(datos: list) -> list[Estacion]:
    """Traduce la respuesta de la CNE v4 (una lista de estaciones)."""
    estaciones = []
    for e in datos:
        ubic = e.get("ubicacion") or {}
        distribuidor = e.get("distribuidor") or {}
        est = Estacion(
            codigo=str(e.get("codigo") or "").strip(),
            razon_social=e.get("razon_social"),
            marca=distribuidor.get("marca"),
            direccion=ubic.get("direccion"),
            region=ubic.get("nombre_region"),
            comuna=ubic.get("nombre_comuna"),
            latitud=ubic.get("latitud"),
            longitud=ubic.get("longitud"),
        )
        # "precios" es un diccionario {código: {...}} y puede venir null.
        for codigo, p in (e.get("precios") or {}).items():
            fecha, hora = p.get("fecha_actualizacion"), p.get("hora_actualizacion")
            est.precios.append(
                Precio(
                    combustible=normalizar_combustible(codigo),
                    atencion=normalizar_atencion(p.get("tipo_atencion")),
                    unidad=p.get("unidad_cobro") or "$/L",
                    precio_texto=p.get("precio"),
                    informado_en=f"{fecha} {hora}" if fecha and hora else fecha,
                )
            )
        estaciones.append(est)
    return estaciones


def leer_bencina_en_linea(datos: dict) -> list[Estacion]:
    """Traduce la respuesta de Bencina en Línea ({"data": [...]})."""
    estaciones = []
    for e in datos["data"]:
        est = Estacion(
            codigo=str(e.get("id") or "").strip(),
            razon_social=None,  # esta fuente no la trae
            marca=str(e["marca"]) if e.get("marca") is not None else None,  # viene como número
            direccion=e.get("direccion"),
            region=e.get("region"),
            comuna=e.get("comuna"),
            latitud=e.get("latitud"),
            longitud=e.get("longitud"),
        )
        for p in e.get("combustibles") or []:
            est.precios.append(
                Precio(
                    combustible=normalizar_combustible(p.get("nombre_corto")),
                    atencion=normalizar_atencion(p.get("tipo_atencion_nombre")),
                    unidad=p.get("unidad_cobro") or "$/L",
                    precio_texto=p.get("precio"),
                    informado_en=p.get("precio_fecha"),
                )
            )
        estaciones.append(est)
    return estaciones


def detectar_fuente(datos) -> str:
    """La CNE devuelve una lista; Bencina en Línea, un objeto con "data"."""
    if isinstance(datos, list):
        return "cne"
    if isinstance(datos, dict) and "data" in datos:
        return "bencinaenlinea"
    raise ValueError("Formato de archivo desconocido")


def momento_desde_nombre(ruta: Path) -> str:
    """Saca la fecha/hora UTC del nombre del archivo, en formato ISO."""
    coincidencia = PATRON_ARCHIVO.search(ruta.name)
    if not coincidencia:
        raise ValueError(f"Nombre de archivo inesperado: {ruta.name}")
    momento = datetime.strptime(coincidencia.group(2), "%Y-%m-%d_%H%M")
    return momento.replace(tzinfo=timezone.utc).isoformat()


# --- Validaciones ------------------------------------------------------------


def a_numero(valor) -> float:
    """Convierte texto a número aceptando coma decimal ("-32,873774").

    Algunas estaciones vienen con coma en vez de punto; es un error de
    formato fácil de corregir, así que lo arreglamos en vez de rechazar.
    """
    if isinstance(valor, str):
        valor = valor.strip()
        if "," in valor and "." not in valor:
            valor = valor.replace(",", ".")
    return float(valor)


def validar_coordenadas(lat, lon) -> tuple[float, float] | None:
    """Devuelve (lat, lon) como números, o None si no son válidas para Chile."""
    try:
        lat, lon = a_numero(lat), a_numero(lon)
    except (TypeError, ValueError):
        return None
    if LATITUD_MIN <= lat <= LATITUD_MAX and LONGITUD_MIN <= lon <= LONGITUD_MAX:
        return lat, lon
    return None


def validar_precio(p: Precio) -> tuple[float | None, str | None]:
    """Devuelve (precio, None) si es válido, o (None, motivo) si no."""
    if p.combustible not in COMBUSTIBLES:
        return None, "combustible desconocido"
    if p.unidad not in RANGO_PRECIO:
        return None, "unidad desconocida"
    try:
        valor = float(p.precio_texto)
    except (TypeError, ValueError):
        return None, "precio vacío o no numérico"
    if valor <= 0:
        return None, "precio cero o negativo"
    minimo, maximo = RANGO_PRECIO[p.unidad]
    if not minimo <= valor <= maximo:
        return None, f"precio fuera de rango ({minimo}-{maximo} {p.unidad})"
    return valor, None


# --- Base de datos -----------------------------------------------------------


def abrir_bd(ruta: Path = RUTA_BD) -> sqlite3.Connection:
    """Abre (o crea) la base y aplica el esquema."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    conexion = sqlite3.connect(ruta)
    conexion.executescript(RUTA_ESQUEMA.read_text(encoding="utf-8"))
    return conexion


def ultimo_precio(bd: sqlite3.Connection, estacion_id: str, combustible: str, atencion: str):
    fila = bd.execute(
        """SELECT precio FROM precios
           WHERE estacion_id = ? AND combustible = ? AND atencion = ?
           ORDER BY observado_en DESC, id DESC LIMIT 1""",
        (estacion_id, combustible, atencion),
    ).fetchone()
    return fila[0] if fila else None


def procesar_archivo(bd: sqlite3.Connection, ruta: Path) -> dict:
    """Procesa un archivo crudo y devuelve un resumen con los conteos.

    Todo se hace en una transacción: si algo falla a la mitad, no queda
    nada a medias en la base.
    """
    contenido = ruta.read_bytes()
    if ruta.suffix == ".gz":
        contenido = gzip.decompress(contenido)
    datos = json.loads(contenido)
    fuente = detectar_fuente(datos)
    observado_en = momento_desde_nombre(ruta)
    estaciones = leer_cne(datos) if fuente == "cne" else leer_bencina_en_linea(datos)

    resumen = {"estaciones": 0, "precios_nuevos": 0, "rechazos": 0}
    vistas_estaciones: set[str] = set()

    def rechazar(estacion, combustible, motivo, valor):
        bd.execute(
            "INSERT INTO rechazos (archivo, estacion, combustible, motivo, valor) VALUES (?, ?, ?, ?, ?)",
            (ruta.name, estacion, combustible, motivo, None if valor is None else str(valor)),
        )
        resumen["rechazos"] += 1

    with bd:  # transacción: commit al final, rollback si hay error
        for est in estaciones:
            if not est.codigo:
                rechazar(None, None, "estación sin código", est.direccion)
                continue
            if est.codigo in vistas_estaciones:
                rechazar(est.codigo, None, "estación duplicada en el archivo", None)
                continue
            vistas_estaciones.add(est.codigo)

            # Coordenadas malas: guardamos la estación igual (sus precios
            # sirven), pero sin ubicación, y dejamos constancia.
            coords = validar_coordenadas(est.latitud, est.longitud)
            if coords is None:
                rechazar(est.codigo, None, "coordenadas inválidas", f"{est.latitud},{est.longitud}")
            lat, lon = coords or (None, None)

            estacion_id = f"{fuente}:{est.codigo}"
            bd.execute(
                """INSERT INTO estaciones (id, fuente, codigo_fuente, razon_social, marca,
                       direccion, region, comuna, latitud, longitud, actualizado_en)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       razon_social = excluded.razon_social, marca = excluded.marca,
                       direccion = excluded.direccion, region = excluded.region,
                       comuna = excluded.comuna, latitud = excluded.latitud,
                       longitud = excluded.longitud, actualizado_en = excluded.actualizado_en""",
                (estacion_id, fuente, est.codigo, est.razon_social, est.marca, est.direccion,
                 est.region, est.comuna, lat, lon, observado_en),
            )
            resumen["estaciones"] += 1

            vistos_precios: set[tuple[str, str]] = set()
            for p in est.precios:
                valor, motivo = validar_precio(p)
                if motivo:
                    rechazar(est.codigo, p.combustible, motivo, p.precio_texto)
                    continue
                clave = (p.combustible, p.atencion)
                if clave in vistos_precios:
                    rechazar(est.codigo, p.combustible, f"precio duplicado ({p.atencion})", p.precio_texto)
                    continue
                vistos_precios.add(clave)

                # Solo guardamos si el precio cambió (o es la primera vez).
                if ultimo_precio(bd, estacion_id, *clave) == valor:
                    continue
                bd.execute(
                    """INSERT INTO precios (estacion_id, combustible, atencion, unidad,
                           precio, informado_en, observado_en)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (estacion_id, p.combustible, p.atencion, p.unidad, valor,
                     p.informado_en, observado_en),
                )
                resumen["precios_nuevos"] += 1

        bd.execute(
            "INSERT INTO ingestas VALUES (?, ?, ?, ?, ?, ?)",
            (ruta.name, fuente, observado_en, resumen["estaciones"],
             resumen["precios_nuevos"], resumen["rechazos"]),
        )
    return resumen


def archivos_pendientes(bd: sqlite3.Connection, carpeta: Path = CARPETA_RAW) -> list[Path]:
    """Archivos crudos aún no procesados, ordenados del más antiguo al más nuevo."""
    procesados = {fila[0] for fila in bd.execute("SELECT archivo FROM ingestas")}
    archivos = [
        r for r in carpeta.glob("estaciones_*.json*")
        if PATRON_ARCHIVO.search(r.name) and r.name not in procesados
    ]
    return sorted(archivos, key=momento_desde_nombre)


def main() -> int:
    bd = abrir_bd()
    pendientes = archivos_pendientes(bd)
    if not pendientes:
        print("No hay archivos nuevos para procesar.")
        return 0

    for ruta in pendientes:
        try:
            r = procesar_archivo(bd, ruta)
        except (ValueError, json.JSONDecodeError) as error:
            print(f"ERROR en {ruta.name}: {error}", file=sys.stderr)
            return 1
        print(f"{ruta.name}: {r['estaciones']} estaciones, "
              f"{r['precios_nuevos']} precios nuevos, {r['rechazos']} rechazos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
