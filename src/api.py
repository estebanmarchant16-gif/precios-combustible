"""
API de consulta de precios de combustible (hito 4).

Lee la base SQLite que arma el normalizador (data/precios.sqlite) y
responde consultas en JSON. La documentación interactiva queda en /docs.

Uso:
    python src/normalizador.py          # primero, armar/actualizar la base
    uvicorn api:app --app-dir src --reload
    # y abrir http://127.0.0.1:8000/docs

Endpoints:
    GET /                                   redirige al mapa
    GET /info                               información y fuente de los datos
    GET /mapa                               mapa interactivo (hito 5)
    GET /estaciones/cercanas                estaciones cerca de un punto
    GET /comunas/{comuna}/precios           precios en una comuna
    GET /comunas/{comuna}/historial         mínimo/promedio/máximo por día
    GET /estaciones/{id}                    detalle y precios actuales
    GET /estaciones/{id}/historial          cambios de precio en el tiempo
    GET /calidad                            datos rechazados, por motivo
"""

import math
import os
import sqlite3
import unicodedata
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse

RAIZ_REPO = Path(__file__).resolve().parent.parent

# La ruta de la base se puede cambiar con la variable de entorno RUTA_BD
# (los tests la usan para apuntar a una base de prueba).
RUTA_BD_POR_DEFECTO = RAIZ_REPO / "data" / "precios.sqlite"
RUTA_MAPA = Path(__file__).resolve().parent / "static" / "mapa.html"

ATRIBUCION = (
    "Datos de la Comisión Nacional de Energía (CNE) de Chile, obtenidos de "
    "api.cne.cl y bencinaenlinea.cl. Los precios son los informados por cada "
    "estación y pueden no estar al día."
)

Combustible = Literal["93", "95", "97", "DI", "KE", "GLP", "GNC"]
Atencion = Literal["asistido", "autoservicio"]

app = FastAPI(
    title="Precios de combustible en Chile",
    description=f"Histórico de precios por estación de servicio.\n\n**Fuente:** {ATRIBUCION}",
    version="0.1.0",
)


# --- Conexión a la base ------------------------------------------------------


def obtener_bd():
    """Abre la base en modo solo lectura para cada consulta y la cierra al final."""
    ruta = Path(os.getenv("RUTA_BD", RUTA_BD_POR_DEFECTO))
    if not ruta.exists():
        raise HTTPException(503, "La base de datos no existe. Corre primero src/normalizador.py")
    # "mode=ro": la API nunca modifica datos.
    conexion = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    conexion.row_factory = sqlite3.Row  # filas que se pueden leer como diccionario
    try:
        yield conexion
    finally:
        conexion.close()


def fuente_vigente(bd: sqlite3.Connection) -> str | None:
    """Fuente de la ingesta más reciente ("cne" o "bencinaenlinea").

    Cada fuente usa códigos de estación distintos, así que si mezcláramos
    ambas, la misma bencinera aparecería dos veces. Mostramos solo la
    fuente con los datos más nuevos.
    """
    fila = bd.execute("SELECT fuente FROM ingestas ORDER BY observado_en DESC LIMIT 1").fetchone()
    return fila["fuente"] if fila else None


# Último precio de cada estación + combustible + atención. Como el
# normalizador solo agrega filas cuando el precio cambia, el último
# registro es el precio vigente.
SQL_PRECIOS_ACTUALES = """
    SELECT p.estacion_id, p.combustible, p.atencion, p.unidad, p.precio,
           p.informado_en, p.observado_en
    FROM precios p
    JOIN (SELECT MAX(id) AS id FROM precios
          GROUP BY estacion_id, combustible, atencion) ultimo ON ultimo.id = p.id
"""


# --- Utilidades --------------------------------------------------------------


def distancia_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia en línea recta sobre la Tierra (fórmula de haversine)."""
    radio_tierra = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * radio_tierra * math.asin(math.sqrt(a))


def sin_tildes(texto: str) -> str:
    """'Ñuñoa' -> 'nunoa', 'Concepción' -> 'concepcion' (para comparar comunas)."""
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).strip().lower()


def estacion_a_dict(fila: sqlite3.Row) -> dict:
    return {
        "id": fila["id"],
        "razon_social": fila["razon_social"],
        "marca": fila["marca"],
        "direccion": fila["direccion"],
        "comuna": fila["comuna"],
        "region": fila["region"],
        "latitud": fila["latitud"],
        "longitud": fila["longitud"],
    }


def precio_a_dict(fila: sqlite3.Row) -> dict:
    return {
        "combustible": fila["combustible"],
        "atencion": fila["atencion"],
        "precio": fila["precio"],
        "unidad": fila["unidad"],
        "informado_en": fila["informado_en"],
    }


def precios_actuales(bd, ids: list[str], combustible=None, atencion=None) -> dict[str, list[dict]]:
    """Precios vigentes de varias estaciones, agrupados por estación."""
    if not ids:
        return {}
    marcas = ",".join("?" * len(ids))
    sql = f"SELECT * FROM ({SQL_PRECIOS_ACTUALES}) WHERE estacion_id IN ({marcas})"
    parametros: list = list(ids)
    if combustible:
        sql += " AND combustible = ?"
        parametros.append(combustible)
    if atencion:
        sql += " AND atencion = ?"
        parametros.append(atencion)
    resultado: dict[str, list[dict]] = {}
    for fila in bd.execute(sql + " ORDER BY combustible, atencion", parametros):
        resultado.setdefault(fila["estacion_id"], []).append(precio_a_dict(fila))
    return resultado


# --- Endpoints ---------------------------------------------------------------


@app.get("/", include_in_schema=False)
def raiz():
    """Quien abre el link principal llega directo al mapa."""
    return RedirectResponse("/mapa")


@app.get("/info", summary="Información de la API")
def inicio(bd: sqlite3.Connection = Depends(obtener_bd)):
    ultima = bd.execute(
        "SELECT archivo, fuente, observado_en FROM ingestas ORDER BY observado_en DESC LIMIT 1"
    ).fetchone()
    return {
        "nombre": app.title,
        "mapa": "/mapa",
        "documentacion": "/docs",
        "fuente_de_datos": ATRIBUCION,
        "ultima_actualizacion": dict(ultima) if ultima else None,
    }


@app.get("/mapa", summary="Mapa interactivo", include_in_schema=False)
def mapa():
    """Página con el mapa. Es un HTML fijo que consulta /estaciones/cercanas."""
    return FileResponse(RUTA_MAPA, media_type="text/html")


@app.get("/estaciones/cercanas", summary="Estaciones cerca de un punto")
def estaciones_cercanas(
    lat: float = Query(..., ge=-90, le=90, description="Latitud, ej. -33.45"),
    lon: float = Query(..., ge=-180, le=180, description="Longitud, ej. -70.66"),
    radio_km: float = Query(5, gt=0, le=50, description="Radio de búsqueda en km"),
    combustible: Combustible | None = Query(None, description="Si se indica, ordena de más barata a más cara"),
    atencion: Atencion | None = None,
    limite: int = Query(20, ge=1, le=200),
    bd: sqlite3.Connection = Depends(obtener_bd),
):
    """Sin combustible: ordena por distancia. Con combustible: de más barata
    a más cara, y solo estaciones que lo venden."""
    # Primero un filtro rápido por "caja" en grados (1° de latitud ≈ 111 km),
    # y después la distancia exacta en Python.
    delta_lat = radio_km / 111.0
    delta_lon = radio_km / (111.0 * max(math.cos(math.radians(lat)), 0.01))
    filas = bd.execute(
        """SELECT * FROM estaciones
           WHERE fuente = ? AND latitud BETWEEN ? AND ? AND longitud BETWEEN ? AND ?""",
        (fuente_vigente(bd), lat - delta_lat, lat + delta_lat, lon - delta_lon, lon + delta_lon),
    ).fetchall()

    cercanas = []
    for fila in filas:
        d = distancia_km(lat, lon, fila["latitud"], fila["longitud"])
        if d <= radio_km:
            cercanas.append((fila, d))

    precios = precios_actuales(bd, [f["id"] for f, _ in cercanas], combustible, atencion)

    resultado = []
    for fila, d in cercanas:
        lista = precios.get(fila["id"], [])
        if (combustible or atencion) and not lista:
            continue  # no vende lo que se pidió
        resultado.append({**estacion_a_dict(fila), "distancia_km": round(d, 2), "precios": lista})

    if combustible:
        resultado.sort(key=lambda e: (min(p["precio"] for p in e["precios"]), e["distancia_km"]))
    else:
        resultado.sort(key=lambda e: e["distancia_km"])
    return {"total": len(resultado), "estaciones": resultado[:limite], "fuente_de_datos": ATRIBUCION}


@app.get("/comunas/{comuna}/precios", summary="Precios en una comuna")
def precios_por_comuna(
    comuna: str,
    combustible: Combustible | None = None,
    atencion: Atencion | None = None,
    bd: sqlite3.Connection = Depends(obtener_bd),
):
    """Estaciones de la comuna con sus precios vigentes, más un resumen
    (mínimo, promedio y máximo) por combustible. No distingue tildes ni
    mayúsculas: "nunoa" encuentra "Ñuñoa"."""
    buscada = sin_tildes(comuna)
    filas = [
        f for f in bd.execute("SELECT * FROM estaciones WHERE fuente = ?", (fuente_vigente(bd),))
        if sin_tildes(f["comuna"]) == buscada
    ]
    if not filas:
        raise HTTPException(404, f"No hay estaciones en la comuna '{comuna}'")

    precios = precios_actuales(bd, [f["id"] for f in filas], combustible, atencion)
    estaciones = [
        {**estacion_a_dict(f), "precios": precios.get(f["id"], [])}
        for f in filas
        if precios.get(f["id"]) or not (combustible or atencion)
    ]

    # Resumen por combustible + atención.
    grupos: dict[tuple, list[float]] = {}
    for lista in precios.values():
        for p in lista:
            grupos.setdefault((p["combustible"], p["atencion"]), []).append(p["precio"])
    resumen = [
        {"combustible": c, "atencion": a, "estaciones": len(v),
         "minimo": min(v), "promedio": round(sum(v) / len(v), 1), "maximo": max(v)}
        for (c, a), v in sorted(grupos.items())
    ]

    return {
        "comuna": filas[0]["comuna"],
        "resumen": resumen,
        "estaciones": estaciones,
        "fuente_de_datos": ATRIBUCION,
    }


@app.get("/comunas/{comuna}/historial", summary="Evolución de precios en una comuna")
def historial_comuna(
    comuna: str,
    combustible: Combustible = Query(..., description="Combustible a graficar"),
    atencion: Atencion | None = None,
    bd: sqlite3.Connection = Depends(obtener_bd),
):
    """Mínimo, promedio y máximo del combustible en la comuna, un punto por día.

    Como solo guardamos los CAMBIOS de precio, para cada día reconstruimos
    el precio vigente de cada estación: el último cambio visto hasta la
    última descarga de ese día.
    """
    fuente = fuente_vigente(bd)
    buscada = sin_tildes(comuna)
    estaciones = [
        f for f in bd.execute("SELECT id, comuna FROM estaciones WHERE fuente = ?", (fuente,))
        if sin_tildes(f["comuna"]) == buscada
    ]
    if not estaciones:
        raise HTTPException(404, f"No hay estaciones en la comuna '{comuna}'")
    ids = [f["id"] for f in estaciones]

    # Último momento de descarga de cada día (en UTC) para la fuente vigente.
    cortes = bd.execute(
        """SELECT substr(observado_en, 1, 10) AS dia, MAX(observado_en) AS corte
           FROM ingestas WHERE fuente = ? GROUP BY dia ORDER BY dia""",
        (fuente,),
    ).fetchall()

    marcas = ",".join("?" * len(ids))
    sql = f"""SELECT estacion_id, atencion, precio, observado_en FROM precios
              WHERE estacion_id IN ({marcas}) AND combustible = ?"""
    parametros: list = [*ids, combustible]
    if atencion:
        sql += " AND atencion = ?"
        parametros.append(atencion)
    cambios = bd.execute(sql + " ORDER BY observado_en, id", parametros).fetchall()

    # Recorremos los cambios en orden y, en cada corte diario, tomamos una
    # "foto" de los precios vigentes.
    vigentes: dict[tuple, float] = {}
    serie = []
    i = 0
    for corte in cortes:
        while i < len(cambios) and cambios[i]["observado_en"] <= corte["corte"]:
            c = cambios[i]
            vigentes[(c["estacion_id"], c["atencion"])] = c["precio"]
            i += 1
        if vigentes:
            valores = list(vigentes.values())
            serie.append({
                "dia": corte["dia"],
                "estaciones": len(valores),
                "minimo": min(valores),
                "promedio": round(sum(valores) / len(valores), 1),
                "maximo": max(valores),
            })

    return {
        "comuna": estaciones[0]["comuna"],
        "combustible": combustible,
        "atencion": atencion,
        "serie": serie,
        "fuente_de_datos": ATRIBUCION,
    }


def buscar_estacion(bd, estacion_id: str) -> sqlite3.Row:
    fila = bd.execute("SELECT * FROM estaciones WHERE id = ?", (estacion_id,)).fetchone()
    if not fila:
        raise HTTPException(404, f"No existe la estación '{estacion_id}'")
    return fila


@app.get("/estaciones/{estacion_id}", summary="Detalle de una estación")
def detalle_estacion(estacion_id: str, bd: sqlite3.Connection = Depends(obtener_bd)):
    fila = buscar_estacion(bd, estacion_id)
    return {
        **estacion_a_dict(fila),
        "precios": precios_actuales(bd, [estacion_id]).get(estacion_id, []),
        "fuente_de_datos": ATRIBUCION,
    }


@app.get("/estaciones/{estacion_id}/historial", summary="Historial de precios de una estación")
def historial_estacion(
    estacion_id: str,
    combustible: Combustible | None = None,
    atencion: Atencion | None = None,
    bd: sqlite3.Connection = Depends(obtener_bd),
):
    """Cada fila es un cambio de precio, del más antiguo al más nuevo.
    `observado_en` es cuándo lo vimos nosotros; `informado_en`, cuándo lo
    informó la estación."""
    buscar_estacion(bd, estacion_id)
    sql = "SELECT * FROM precios WHERE estacion_id = ?"
    parametros: list = [estacion_id]
    if combustible:
        sql += " AND combustible = ?"
        parametros.append(combustible)
    if atencion:
        sql += " AND atencion = ?"
        parametros.append(atencion)
    filas = bd.execute(sql + " ORDER BY combustible, atencion, observado_en, id", parametros)
    return {
        "estacion_id": estacion_id,
        "historial": [{**precio_a_dict(f), "observado_en": f["observado_en"]} for f in filas],
        "fuente_de_datos": ATRIBUCION,
    }


@app.get("/calidad", summary="Calidad de los datos")
def calidad(bd: sqlite3.Connection = Depends(obtener_bd)):
    """Cuántos datos se rechazaron en la última ingesta y por qué, más
    algunos ejemplos para revisar."""
    ultima = bd.execute("SELECT * FROM ingestas ORDER BY observado_en DESC LIMIT 1").fetchone()
    if not ultima:
        return {"ultima_ingesta": None, "rechazos_por_motivo": []}
    por_motivo = bd.execute(
        """SELECT motivo, COUNT(*) AS cantidad FROM rechazos WHERE archivo = ?
           GROUP BY motivo ORDER BY cantidad DESC""",
        (ultima["archivo"],),
    ).fetchall()
    ejemplos = bd.execute(
        "SELECT estacion, combustible, motivo, valor FROM rechazos WHERE archivo = ? LIMIT 20",
        (ultima["archivo"],),
    ).fetchall()
    return {
        "ultima_ingesta": dict(ultima),
        "rechazos_por_motivo": [dict(f) for f in por_motivo],
        "ejemplos": [dict(f) for f in ejemplos],
    }
