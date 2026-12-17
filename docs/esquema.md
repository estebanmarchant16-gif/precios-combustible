# Normalizador y esquema (hito 2)

`src/normalizador.py` lee los archivos crudos de `data/raw/` y los carga en
`data/precios.sqlite` (la base no se sube a GitHub; se puede regenerar
siempre desde los crudos).

```bash
python src/normalizador.py     # procesa solo los archivos nuevos
pytest                          # corre los tests (pip install -r requirements-dev.txt)
```

## Tablas

| Tabla | Qué guarda |
|---|---|
| `estaciones` | Una fila por estación. `id` = `<fuente>:<código>`, por ejemplo `cne:ab1510101`. |
| `precios` | Histórico. Una fila nueva **solo cuando el precio cambia** para esa estación + combustible + atención. |
| `rechazos` | Cada dato descartado, con el archivo, el motivo y el valor original. |
| `ingestas` | Archivos ya procesados y sus conteos, para no procesarlos dos veces. |

El esquema completo está en `src/esquema.sql`.

## Reglas de limpieza

- **Combustible**: se quita el prefijo `A` (`A93` → `93`, `ADI` → `DI`) y la
  modalidad se guarda aparte en `atencion` (`asistido` / `autoservicio`),
  tomada del campo de atención que trae cada precio.
- **Precio** se rechaza si está vacío, no es número, es 0 o negativo, o cae
  fuera del rango razonable: 500–3.000 $/L para líquidos y 200–2.000 $/m3
  para GLP y GNC.
- **Coordenadas**: se acepta coma decimal (`-32,87` → `-32.87`). Si quedan
  fuera de Chile o no se pueden leer, la estación se guarda **sin ubicación**
  (sus precios igual sirven) y queda el registro en `rechazos`.
- **Duplicados**: una estación repetida en el mismo archivo, o el mismo
  combustible + atención dos veces en una estación, se rechaza la segunda vez.

## Lo que encontramos en los datos reales (17-dic-2026)

- CNE: 1.817 estaciones, 8.823 precios válidos, 14 rechazos (todos precios
  absurdos: 1, 62, 153, 11.495 y 99.999,999 $/L).
- Dos estaciones vienen con coma decimal en las coordenadas; se corrigen.
- Bencina en Línea repite a veces el mismo combustible dos veces en una estación.
- **Ojo**: las dos fuentes se contradicen en la atención. La CNE dice que
  `93` es asistido y `A93` autoservicio; Bencina en Línea dice lo contrario.
  Usamos lo que dice el campo de atención de cada fuente, pero vale la pena
  verificarlo en terreno.
- Los códigos de estación son distintos en cada fuente (`ab1510101` en la
  CNE, `29` en Bencina en Línea), así que por ahora son estaciones separadas
  en la base. Unirlas queda pendiente.
