"""Tests de la ingesta (sin internet): solo revisan el guardado y la validación."""

import gzip
from datetime import datetime, timezone

import ingesta


def test_guardar_comprime_y_respeta_el_contenido(tmp_path, monkeypatch):
    monkeypatch.setattr(ingesta, "CARPETA_RAW", tmp_path)
    contenido = b'[{"codigo": "aa0000001"}]'
    momento = datetime(2026, 12, 17, 11, 5, tzinfo=timezone.utc)

    ruta = ingesta.guardar(contenido, "cne", momento)

    assert ruta.name == "estaciones_cne_2026-12-17_1105.json.gz"
    assert gzip.decompress(ruta.read_bytes()) == contenido


def test_aviso_de_la_cne_no_cuenta_como_datos():
    # La CNE responde 200 con este JSON cuando el token falla.
    try:
        ingesta.extraer_estaciones(b'{"status": "Authorization Token not found"}')
    except ValueError:
        return
    raise AssertionError("Debió lanzar ValueError")
