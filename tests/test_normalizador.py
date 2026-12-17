"""Tests del normalizador. No usan internet: trabajan sobre archivos de
muestra pequeños en tests/fixtures/ y una base SQLite temporal."""

import gzip
import json
import shutil
from pathlib import Path

import pytest

import normalizador as n

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def bd(tmp_path):
    """Una base de datos nueva y vacía para cada test."""
    conexion = n.abrir_bd(tmp_path / "prueba.sqlite")
    yield conexion
    conexion.close()


def copiar(tmp_path, fixture, nombre):
    """Copia una muestra a tmp_path con el nombre que usaría la ingesta."""
    destino = tmp_path / nombre
    shutil.copy(FIXTURES / fixture, destino)
    return destino


def motivos(bd):
    return sorted(f[0] for f in bd.execute("SELECT motivo FROM rechazos"))


def test_cne_guarda_estaciones_y_precios_validos(bd, tmp_path):
    ruta = copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0200.json")
    r = n.procesar_archivo(bd, ruta)

    # 3 estaciones distintas (la 4ª es un código repetido).
    assert r["estaciones"] == 3
    # Válidos: 93 asistido, 93 autoservicio y GLP.
    assert r["precios_nuevos"] == 3
    filas = bd.execute(
        "SELECT estacion_id, combustible, atencion, precio FROM precios ORDER BY 1, 2, 3"
    ).fetchall()
    assert filas == [
        ("cne:aa0000001", "93", "asistido", 1556.0),
        ("cne:aa0000001", "93", "autoservicio", 1530.0),  # "A93" -> "93"
        ("cne:aa0000002", "GLP", "asistido", 625.0),
    ]


def test_cne_registra_cada_rechazo_con_su_motivo(bd, tmp_path):
    ruta = copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0200.json")
    n.procesar_archivo(bd, ruta)
    assert motivos(bd) == sorted([
        "precio fuera de rango (500-3000 $/L)",  # DI a 99.999,999
        "precio vacío o no numérico",            # 97 nulo
        "combustible desconocido",               # XYZ
        "precio cero o negativo",                # 95 a 0
        "coordenadas inválidas",                 # estación en Madrid
        "estación duplicada en el archivo",      # aa0000001 dos veces
    ])


def test_coordenadas_con_coma_decimal_se_corrigen(bd, tmp_path):
    ruta = copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0200.json")
    n.procesar_archivo(bd, ruta)
    lat, lon = bd.execute(
        "SELECT latitud, longitud FROM estaciones WHERE id = 'cne:aa0000002'"
    ).fetchone()
    assert (lat, lon) == (-32.873774, -71.2423)


def test_estacion_con_coordenadas_malas_queda_sin_ubicacion(bd, tmp_path):
    ruta = copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0200.json")
    n.procesar_archivo(bd, ruta)
    fila = bd.execute(
        "SELECT latitud, longitud FROM estaciones WHERE id = 'cne:aa0000003'"
    ).fetchone()
    assert fila == (None, None)


def test_precio_solo_se_guarda_si_cambia(bd, tmp_path):
    primero = copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0200.json")
    n.procesar_archivo(bd, primero)

    # Misma información una hora después: no debe agregar filas.
    igual = copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0300.json")
    assert n.procesar_archivo(bd, igual)["precios_nuevos"] == 0

    # Cambia el precio de la 93 asistida: debe agregar solo esa fila.
    datos = json.loads((FIXTURES / "cne_muestra.json").read_text(encoding="utf-8"))
    datos[0]["precios"]["93"]["precio"] = "1570.000"
    cambio = tmp_path / "estaciones_cne_2026-12-17_0400.json"
    cambio.write_text(json.dumps(datos), encoding="utf-8")
    assert n.procesar_archivo(bd, cambio)["precios_nuevos"] == 1

    historia = bd.execute(
        """SELECT precio FROM precios WHERE estacion_id = 'cne:aa0000001'
           AND combustible = '93' AND atencion = 'asistido' ORDER BY observado_en"""
    ).fetchall()
    assert historia == [(1556.0,), (1570.0,)]


def test_archivo_ya_procesado_no_se_repite(bd, tmp_path):
    copiar(tmp_path, "cne_muestra.json", "estaciones_cne_2026-12-17_0200.json")
    assert len(n.archivos_pendientes(bd, tmp_path)) == 1
    n.procesar_archivo(bd, tmp_path / "estaciones_cne_2026-12-17_0200.json")
    assert n.archivos_pendientes(bd, tmp_path) == []


def test_bencina_en_linea_como_respaldo(bd, tmp_path):
    ruta = copiar(tmp_path, "bencinaenlinea_muestra.json",
                  "estaciones_bencinaenlinea_2026-12-17_0200.json")
    r = n.procesar_archivo(bd, ruta)
    assert r["estaciones"] == 1
    assert r["precios_nuevos"] == 2
    assert motivos(bd) == ["precio duplicado (autoservicio)"]
    fila = bd.execute("SELECT fuente, marca FROM estaciones").fetchone()
    assert fila == ("bencinaenlinea", "5")


def test_fecha_desde_nombre_de_archivo_antiguo_y_nuevo():
    # Los primeros archivos no tenían la fuente en el nombre.
    assert n.momento_desde_nombre(Path("estaciones_2026-12-17_0148.json")) == "2026-12-17T01:48:00+00:00"
    assert n.momento_desde_nombre(Path("estaciones_cne_2026-12-17_0203.json")) == "2026-12-17T02:03:00+00:00"


def test_lee_archivos_comprimidos_con_gzip(bd, tmp_path):
    # La ingesta guarda los crudos como .json.gz desde el hito 3.
    ruta = tmp_path / "estaciones_cne_2026-12-17_0200.json.gz"
    ruta.write_bytes(gzip.compress((FIXTURES / "cne_muestra.json").read_bytes()))
    assert n.archivos_pendientes(bd, tmp_path) == [ruta]
    assert n.procesar_archivo(bd, ruta)["precios_nuevos"] == 3
