# precios-combustible

Histórico de precios de combustible por estación en Chile, con API y mapa.

## Estado

- [x] Hito 1: ingesta de la respuesta cruda
- [x] Hito 2: normalizador y esquema ([docs/esquema.md](docs/esquema.md))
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

# 3. Configurar las credenciales de la API de la CNE
#    Copia .env.example como .env y completa CNE_EMAIL y CNE_PASSWORD.
#    (Si no hay .env, el script usa Bencina en Línea como respaldo.)

# 4. Descargar los precios actuales
python src/ingesta.py
```

Si todo sale bien, verás algo como:

```
OK: <N> estaciones de 'cne' guardadas en data/raw/estaciones_cne_2026-12-17_0145.json (<tamaño> KB)
```

Luego, para pasar los crudos a la base SQLite (`data/precios.sqlite`):

```bash
python src/normalizador.py
```

Y para correr los tests: `pip install -r requirements-dev.txt` y luego `pytest`.

La hora del nombre del archivo está en UTC, y el nombre indica la fuente usada (`cne` o `bencinaenlinea`).

## Fuente de datos

Precios publicados por la Comisión Nacional de Energía. La fuente principal es la [API oficial de la CNE](https://api.cne.cl) (v4, requiere cuenta) y el respaldo es [Bencina en Línea](https://www.bencinaenlinea.cl). Detalle de los campos y sus problemas conocidos en [docs/fuente.md](docs/fuente.md).

## Licencia

MIT
