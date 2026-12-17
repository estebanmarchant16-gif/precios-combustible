# precios-combustible

Histórico de precios de combustible por estación en Chile, con API y mapa.

## Estado

- [x] Hito 1: ingesta de la respuesta cruda
- [ ] Hito 2: normalizador y esquema
- [ ] Hito 3: ingesta programada (GitHub Actions)
- [ ] Hito 4: API de consulta (FastAPI)
- [ ] Hito 5: mapa
- [ ] Hito 6: histórico visible

## Correrlo localmente

Requiere Python 3.10 o superior.

```bash
# 1. Crear y activar un entorno virtual
python -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Descargar los precios actuales
python src/ingesta.py
```

Si todo sale bien, verás algo como:

```
OK: <N> estaciones guardadas en data/raw/estaciones_2026-12-17_0145.json (<tamaño> KB)
```

La hora del nombre del archivo está en UTC.

## Fuente de datos

Precios publicados por la Comisión Nacional de Energía a través de [Bencina en Línea](https://www.bencinaenlinea.cl). Detalle de los campos y sus problemas conocidos en [docs/fuente.md](docs/fuente.md).

## Licencia

MIT
