# precios-combustible

Histórico de precios de combustible por estación en Chile, con API y mapa.

**Pruébalo en línea:** [precios-combustible.onrender.com](https://precios-combustible.onrender.com) · [documentación de la API](https://precios-combustible.onrender.com/docs)

> Está en el plan gratuito de Render: si nadie lo visita en 15 minutos se duerme, y la primera carga tarda alrededor de un minuto.

## Estado

- [x] Hito 1: ingesta de la respuesta cruda
- [x] Hito 2: normalizador y esquema ([docs/esquema.md](docs/esquema.md))
- [x] Hito 3: ingesta programada (GitHub Actions)
- [x] Hito 4: API de consulta (FastAPI)
- [x] Hito 5: mapa
- [x] Hito 6: histórico visible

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
OK: <N> estaciones de 'cne' guardadas en data/raw/estaciones_cne_2026-12-17_0145.json.gz (<tamaño> KB)
```

Luego, para pasar los crudos a la base SQLite (`data/precios.sqlite`):

```bash
python src/normalizador.py
```

Y para correr los tests: `pip install -r requirements-dev.txt` y luego `pytest`.

La hora del nombre del archivo está en UTC, y el nombre indica la fuente usada (`cne` o `bencinaenlinea`).

## API de consulta

Con la base ya armada (`python src/normalizador.py`):

```bash
uvicorn api:app --app-dir src --reload
```

Abre http://127.0.0.1:8000 (te lleva al mapa), o http://127.0.0.1:8000/docs para probar los endpoints.

El mapa colorea cada estación de verde (más barata) a rojo (más cara) entre las que se ven en pantalla, y marca con borde punteado y ⚠️ los precios informados hace más de 14 días.
Al hacer clic en una estación (o en "📈 Ver historial") se abren dos gráficos:
la evolución del precio en esa estación y el mínimo/promedio/máximo de su comuna.
Con pocos días de datos se muestra un aviso en vez del gráfico.

Endpoints:

| Endpoint | Qué devuelve |
|---|---|
| `GET /info` | Información de la API y fecha de la última descarga |
| `GET /estaciones/cercanas?lat=-33.45&lon=-70.66&radio_km=3&combustible=93` | Estaciones en el radio; con combustible, de más barata a más cara |
| `GET /comunas/{comuna}/precios` | Estaciones de la comuna y mínimo/promedio/máximo por combustible |
| `GET /comunas/{comuna}/historial?combustible=93` | Mínimo, promedio y máximo por día en la comuna |
| `GET /estaciones/{id}` | Detalle y precios vigentes (`id` como `cne:ab1510101`) |
| `GET /estaciones/{id}/historial` | Cada cambio de precio en el tiempo |
| `GET /calidad` | Datos rechazados en la última ingesta, por motivo |

Combustibles: `93`, `95`, `97`, `DI` (diésel), `KE` (kerosene), `GLP`, `GNC`.
Atención: `asistido` o `autoservicio`. Solo se muestran las estaciones de la
fuente más reciente (CNE o Bencina en Línea), para no repetir bencineras.

## Publicación (Render)

El archivo `render.yaml` publica la API y el mapa en [Render](https://render.com)
con el plan gratuito. En cada deploy se instala todo y se reconstruye la base
desde `data/raw/`; como GitHub Actions hace commit de cada descarga, Render
redepliega solo y los datos quedan al día.

En el plan gratuito el servicio se duerme tras 15 minutos sin visitas y la
primera visita después tarda alrededor de un minuto en despertar.

## Ingesta automática (GitHub Actions)

El workflow `.github/workflows/ingesta.yml` corre todos los días a las 08:05 y
20:05 (hora de Chile en verano): descarga los precios, guarda el crudo
comprimido en `data/raw/` y hace commit. GitHub puede atrasarse algunos minutos.

Para que use la API de la CNE hay que agregar dos *secrets* al repo, en
**Settings → Secrets and variables → Actions → New repository secret**:

- `CNE_EMAIL`
- `CNE_PASSWORD`

Para correrlo a mano: pestaña **Actions → Ingesta programada → Run workflow**.
Cada ejecución deja la base `precios.sqlite` para descargar (en la página
de la ejecución, sección *Artifacts*) durante 7 días.

## Fuente de datos

Precios publicados por la Comisión Nacional de Energía. La fuente principal es la [API oficial de la CNE](https://api.cne.cl) (v4, requiere cuenta) y el respaldo es [Bencina en Línea](https://www.bencinaenlinea.cl). Detalle de los campos y sus problemas conocidos en [docs/fuente.md](docs/fuente.md).

## Licencia

MIT
