"""Tests de la API con TestClient (sin internet ni servidor real).

Arma una base de prueba con el normalizador a partir de la muestra de la
CNE, más una estación extra cercana y más barata, y un cambio de precio.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import normalizador
from api import app

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    datos = json.loads((FIXTURES / "cne_muestra.json").read_text(encoding="utf-8"))
    # Estación extra en Santiago, ~1,4 km de la primera y con 93 más barata.
    datos.append({
        "codigo": "aa0000004",
        "razon_social": "Estación Barata SpA",
        "distribuidor": {"marca": "MARCA D"},
        "ubicacion": {"nombre_region": "Metropolitana", "nombre_comuna": "Santiago",
                      "direccion": "Otra Calle 789", "latitud": "-33.46", "longitud": "-70.65"},
        "precios": {"93": {"unidad_cobro": "$/L", "precio": "1500.000",
                           "fecha_actualizacion": "2026-12-10", "hora_actualizacion": "09:00:00",
                           "tipo_atencion": "Asistido"}},
    })
    crudos = tmp_path / "raw"
    crudos.mkdir()
    (crudos / "estaciones_cne_2026-12-17_0200.json").write_text(json.dumps(datos), encoding="utf-8")
    # Una hora después sube la 93 asistida de la primera estación.
    datos[0]["precios"]["93"]["precio"] = "1570.000"
    (crudos / "estaciones_cne_2026-12-17_0300.json").write_text(json.dumps(datos), encoding="utf-8")

    ruta_bd = tmp_path / "prueba.sqlite"
    bd = normalizador.abrir_bd(ruta_bd)
    for ruta in normalizador.archivos_pendientes(bd, crudos):
        normalizador.procesar_archivo(bd, ruta)
    bd.close()

    monkeypatch.setenv("RUTA_BD", str(ruta_bd))
    return TestClient(app)


def test_inicio_muestra_la_fuente(cliente):
    r = cliente.get("/info")
    assert r.status_code == 200
    assert "Comisión Nacional de Energía" in r.json()["fuente_de_datos"]
    assert r.json()["ultima_actualizacion"]["fuente"] == "cne"


def test_cercanas_ordena_por_distancia(cliente):
    r = cliente.get("/estaciones/cercanas", params={"lat": -33.45, "lon": -70.66, "radio_km": 5})
    ids = [e["id"] for e in r.json()["estaciones"]]
    assert ids == ["cne:aa0000001", "cne:aa0000004"]  # Los Andes queda fuera del radio
    assert r.json()["estaciones"][0]["distancia_km"] == 0


def test_cercanas_con_combustible_ordena_por_precio(cliente):
    r = cliente.get("/estaciones/cercanas",
                    params={"lat": -33.45, "lon": -70.66, "combustible": "93", "atencion": "asistido"})
    estaciones = r.json()["estaciones"]
    assert [e["id"] for e in estaciones] == ["cne:aa0000004", "cne:aa0000001"]
    assert estaciones[1]["precios"][0]["precio"] == 1570.0  # el precio vigente, no el antiguo


def test_cercanas_rechaza_combustible_desconocido(cliente):
    r = cliente.get("/estaciones/cercanas", params={"lat": -33.45, "lon": -70.66, "combustible": "XYZ"})
    assert r.status_code == 422


def test_comuna_sin_tildes_ni_mayusculas(cliente):
    r = cliente.get("/comunas/LOS ANDES/precios")
    assert r.status_code == 200
    assert r.json()["comuna"] == "Los Andes"
    assert r.json()["resumen"] == [{"combustible": "GLP", "atencion": "asistido", "estaciones": 1,
                                    "minimo": 625.0, "promedio": 625.0, "maximo": 625.0}]


def test_comuna_resumen_por_combustible(cliente):
    r = cliente.get("/comunas/santiago/precios", params={"combustible": "93", "atencion": "asistido"})
    assert r.json()["resumen"] == [{"combustible": "93", "atencion": "asistido", "estaciones": 2,
                                    "minimo": 1500.0, "promedio": 1535.0, "maximo": 1570.0}]


def test_comuna_inexistente_da_404(cliente):
    assert cliente.get("/comunas/Narnia/precios").status_code == 404


def test_historial_muestra_cada_cambio(cliente):
    r = cliente.get("/estaciones/cne:aa0000001/historial",
                    params={"combustible": "93", "atencion": "asistido"})
    assert [h["precio"] for h in r.json()["historial"]] == [1556.0, 1570.0]


def test_detalle_y_estacion_inexistente(cliente):
    r = cliente.get("/estaciones/cne:aa0000001")
    assert r.status_code == 200
    assert {p["atencion"] for p in r.json()["precios"]} == {"asistido", "autoservicio"}
    assert cliente.get("/estaciones/cne:noexiste").status_code == 404


def test_calidad_agrupa_rechazos_por_motivo(cliente):
    r = cliente.get("/calidad")
    motivos = {m["motivo"]: m["cantidad"] for m in r.json()["rechazos_por_motivo"]}
    assert motivos["precio fuera de rango (500-3000 $/L)"] == 1
    assert r.json()["ultima_ingesta"]["archivo"] == "estaciones_cne_2026-12-17_0300.json"


def test_mapa_se_sirve_con_atribucion(cliente):
    r = cliente.get("/mapa")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Comisión Nacional de Energía" in r.text
    assert "/estaciones/cercanas" in r.text


def test_historial_de_comuna_un_punto_por_dia(cliente):
    r = cliente.get("/comunas/santiago/historial", params={"combustible": "93", "atencion": "asistido"})
    assert r.status_code == 200
    # Las dos descargas de prueba son del mismo día: un solo punto, con
    # los precios vigentes al final del día (1.570 y 1.500).
    assert r.json()["serie"] == [{"dia": "2026-12-17", "estaciones": 2,
                                  "minimo": 1500.0, "promedio": 1535.0, "maximo": 1570.0}]


def test_historial_de_comuna_requiere_combustible(cliente):
    assert cliente.get("/comunas/santiago/historial").status_code == 422


def test_historial_de_comuna_arrastra_precios_sin_cambio(cliente, tmp_path):
    # Al día siguiente solo cambia la estación barata (1.500 -> 1.490).
    # La otra sigue en 1.570 aunque no tenga fila nueva en la base.
    import os
    datos = json.loads((FIXTURES / "cne_muestra.json").read_text(encoding="utf-8"))
    datos[0]["precios"]["93"]["precio"] = "1570.000"
    datos.append({"codigo": "aa0000004", "distribuidor": {}, "precios": {"93": {
        "unidad_cobro": "$/L", "precio": "1490.000", "tipo_atencion": "Asistido"}},
        "ubicacion": {"nombre_comuna": "Santiago", "latitud": "-33.46", "longitud": "-70.65"}})
    ruta = tmp_path / "estaciones_cne_2026-12-18_1100.json"
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    bd = normalizador.abrir_bd(Path(os.environ["RUTA_BD"]))
    normalizador.procesar_archivo(bd, ruta)
    bd.close()

    serie = cliente.get("/comunas/santiago/historial",
                        params={"combustible": "93", "atencion": "asistido"}).json()["serie"]
    assert [(p["dia"], p["minimo"], p["maximo"]) for p in serie] == [
        ("2026-12-17", 1500.0, 1570.0),
        ("2026-12-18", 1490.0, 1570.0),
    ]


def test_raiz_redirige_al_mapa(cliente):
    r = cliente.get("/", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"] == "/mapa"
