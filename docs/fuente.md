# Fuente principal: API oficial de la CNE (v4)

1. Login: `POST https://api.cne.cl/api/login` con formulario (`email`, `password`). Devuelve `{"token": "..."}`.
2. Estaciones: `GET https://api.cne.cl/api/v4/estaciones` con encabezado `Authorization: Bearer <token>`.

Detalles a tener en cuenta (verificados en diciembre 2026):

- Hay que enviar `Accept: application/json`; sin él, un login fallido redirige (302) a una página web.
- Con token inválido o ausente, la API responde **código 200** con `{"status": "Authorization Token not found"}`. El script lo detecta y pasa al respaldo.
- Límite informado por la API: 60 consultas por minuto (`X-RateLimit-Limit`).
- Las credenciales van en `.env` (ver `.env.example`), nunca en el código.

La documentación de abajo corresponde a la fuente de respaldo.

# Fuente de datos: Bencina en Línea

## Endpoint

```
GET https://api.bencinaenlinea.cl/api/busqueda_estacion_filtro
```

- No requiere token ni parámetros.
- Devuelve **todas** las estaciones de servicio del país en una sola respuesta.
- Es la misma API que usa el sitio público [bencinaenlinea.cl](https://www.bencinaenlinea.cl), de la Comisión Nacional de Energía (CNE).

> Pendiente: revisar los términos de uso del sitio y atribuir la fuente de forma visible en la aplicación.

## Por qué esta fuente

- `api.cne.cl` respondía 404 al momento de empezar el proyecto (diciembre 2026).
- La API de energiaabierta.cl estaba "en mantención".
- El CSV de Energía Abierta trae longitudes rotas (en notación científica).

## Forma de la respuesta

```json
{
  "data": [
    {
      "id": 1234,
      "marca": 5,
      "direccion": "Av. Ejemplo 123",
      "latitud": "-33.45",
      "longitud": "-70.66",
      "region": "...",
      "comuna": "...",
      "combustibles": [
        {
          "nombre_corto": "93",
          "precio": "1620.000",
          "precio_fecha": "...",
          "tipo_atencion_nombre": "..."
        }
      ]
    }
  ]
}
```

(El ejemplo es ilustrativo: los valores reales hay que verlos en un archivo de `data/raw/`.)

### Campos de cada estación

| Campo | Qué es | Ojo con |
|---|---|---|
| `id` | Identificador de la estación | Verificar comparando ingestas que sea estable en el tiempo |
| `marca` | Número de la marca (no el nombre) | Se traduce con el catálogo `marca_ciudadano` |
| `direccion` | Dirección en texto libre | Formato inconsistente |
| `latitud`, `longitud` | Ubicación | Revisar tipo (texto o número), valores vacíos o invertidos |
| `region`, `comuna` | Ubicación administrativa | Nombres de comuna pueden venir escritos distinto |
| `combustibles` | Lista de precios por combustible | Puede venir vacía |

### Campos de cada combustible

| Campo | Qué es | Ojo con |
|---|---|---|
| `nombre_corto` | Tipo de combustible (93, 95, 97, diésel, etc.) | Se traduce con el catálogo `combustible_ciudadano` |
| `precio` | Precio por litro, **como texto** (`"1620.000"`) | Hay que convertirlo a número; revisar ceros y valores absurdos |
| `precio_fecha` | Cuándo se informó ese precio | Puede ser antiguo si la estación dejó de reportar |
| `tipo_atencion_nombre` | Tipo de atención (asistida, autoservicio) | Una estación puede tener el mismo combustible con dos precios |

## Cosas por documentar después de las primeras ingestas

- [ ] Cuántas estaciones trae cada respuesta y si el número cambia
- [ ] Qué campos vienen vacíos o nulos y con qué frecuencia
- [ ] Si los `id` se mantienen entre días
- [ ] Rango real de precios por combustible (para detectar valores absurdos)
- [ ] Cada cuánto cambia `precio_fecha`
