-- Esquema de la base de datos SQLite del proyecto.
-- Se aplica automáticamente desde normalizador.py ("IF NOT EXISTS" permite
-- ejecutarlo muchas veces sin borrar nada).

-- Una fila por estación de servicio. Se actualiza con cada ingesta.
CREATE TABLE IF NOT EXISTS estaciones (
    id              TEXT PRIMARY KEY,   -- "<fuente>:<código en la fuente>", ej. "cne:ab1510101"
    fuente          TEXT NOT NULL,      -- "cne" o "bencinaenlinea"
    codigo_fuente   TEXT NOT NULL,      -- identificador tal como viene en la fuente
    razon_social    TEXT,
    marca           TEXT,
    direccion       TEXT,
    region          TEXT,
    comuna          TEXT,
    latitud         REAL,               -- NULL si la coordenada venía mala
    longitud        REAL,
    actualizado_en  TEXT NOT NULL       -- última ingesta que vio esta estación (UTC)
);

-- Histórico de precios. Solo se agrega una fila cuando el precio CAMBIA
-- respecto del último guardado para esa estación + combustible + atención.
CREATE TABLE IF NOT EXISTS precios (
    id              INTEGER PRIMARY KEY,
    estacion_id     TEXT NOT NULL REFERENCES estaciones(id),
    combustible     TEXT NOT NULL,      -- 93, 95, 97, DI, KE, GLP, GNC
    atencion        TEXT NOT NULL,      -- "asistido" o "autoservicio"
    unidad          TEXT NOT NULL,      -- "$/L" o "$/m3"
    precio          REAL NOT NULL,
    informado_en    TEXT,               -- cuándo la estación informó el precio (según la fuente)
    observado_en    TEXT NOT NULL       -- cuándo lo descargamos nosotros (UTC)
);

CREATE INDEX IF NOT EXISTS idx_precios_clave
    ON precios (estacion_id, combustible, atencion, observado_en);

-- Registros descartados, con el motivo. Nada se descarta en silencio.
CREATE TABLE IF NOT EXISTS rechazos (
    id              INTEGER PRIMARY KEY,
    archivo         TEXT NOT NULL,      -- archivo crudo de donde salió
    estacion        TEXT,               -- código de la estación (si se conoce)
    combustible     TEXT,
    motivo          TEXT NOT NULL,
    valor           TEXT                -- el valor problemático, para revisarlo
);

-- Archivos crudos ya procesados, para no procesar dos veces el mismo.
CREATE TABLE IF NOT EXISTS ingestas (
    archivo         TEXT PRIMARY KEY,
    fuente          TEXT NOT NULL,
    observado_en    TEXT NOT NULL,
    estaciones      INTEGER NOT NULL,
    precios_nuevos  INTEGER NOT NULL,
    rechazos        INTEGER NOT NULL
);
