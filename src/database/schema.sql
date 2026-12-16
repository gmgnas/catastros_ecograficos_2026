PRAGMA foreign_keys = ON;

-- 1. Localidades
CREATE TABLE IF NOT EXISTS localidades (
    id_localidad INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre_localidad TEXT NOT NULL UNIQUE,
    provincia TEXT NOT NULL DEFAULT 'Chubut',
    creado_en TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 2. Escuelas
CREATE TABLE IF NOT EXISTS escuelas (
    id_escuela INTEGER PRIMARY KEY AUTOINCREMENT,
    numero_escuela TEXT NOT NULL,
    nombre_escuela TEXT NOT NULL,
    id_localidad INTEGER NOT NULL,
    creado_en TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CONSTRAINT fk_escuelas_localidad
        FOREIGN KEY (id_localidad) REFERENCES localidades (id_localidad)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT uq_escuela_numero_localidad
        UNIQUE (numero_escuela, id_localidad)
);

-- 3. Historial de procesamiento (trazabilidad de cada corrida ETL)
CREATE TABLE IF NOT EXISTS historial_procesamiento (
    id_corrida INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_ejecucion TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    archivo_excel TEXT NOT NULL,
    hash_archivo TEXT,
    total_hojas INTEGER NOT NULL DEFAULT 0,
    registros_leidos INTEGER NOT NULL DEFAULT 0,
    registros_validos INTEGER NOT NULL DEFAULT 0,
    errores_detectados INTEGER NOT NULL DEFAULT 0,
    estado TEXT NOT NULL DEFAULT 'INICIADO'
        CHECK (estado IN ('INICIADO', 'COMPLETADO', 'COMPLETADO_CON_OBSERVACIONES', 'ERROR'))
);

-- 4. Relevamientos (soporta comparaciones entre distintos años y períodos)
CREATE TABLE IF NOT EXISTS relevamientos (
    id_relevamiento INTEGER PRIMARY KEY AUTOINCREMENT,
    id_escuela INTEGER NOT NULL,
    id_corrida INTEGER NOT NULL,
    fecha_relevamiento TEXT NOT NULL, -- Formato ISO YYYY-MM-DD
    anio_relevamiento INTEGER NOT NULL CHECK (anio_relevamiento BETWEEN 1990 AND 2100),
    periodo_relevamiento TEXT NOT NULL DEFAULT 'ANUAL', -- Ej: '2025', '2026', '2026-1S'
    matricula_total INTEGER CHECK (matricula_total IS NULL OR matricula_total >= 0),
    archivo_origen TEXT NOT NULL,
    hoja_origen TEXT NOT NULL,
    creado_en TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CONSTRAINT fk_relevamientos_escuela
        FOREIGN KEY (id_escuela) REFERENCES escuelas (id_escuela)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_relevamientos_corrida
        FOREIGN KEY (id_corrida) REFERENCES historial_procesamiento (id_corrida)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT uq_relevamiento_escuela_fecha_hoja
        UNIQUE (id_escuela, fecha_relevamiento, hoja_origen)
);

-- 5. Alumnos (capa operativa nominal - acceso restringido)
CREATE TABLE IF NOT EXISTS alumnos (
    id_alumno INTEGER PRIMARY KEY AUTOINCREMENT,
    dni TEXT,
    nombre_apellido TEXT,
    fecha_nacimiento TEXT, -- Formato ISO YYYY-MM-DD si es válida
    sexo TEXT CHECK (sexo IS NULL OR sexo IN ('M', 'F', 'X', 'NO_ESPECIFICADO')),
    id_escuela INTEGER,
    creado_en TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CONSTRAINT fk_alumnos_escuela
        FOREIGN KEY (id_escuela) REFERENCES escuelas (id_escuela)
        ON UPDATE CASCADE ON DELETE SET NULL
);

-- 6. Catálogo de resultados
CREATE TABLE IF NOT EXISTS resultados (
    id_resultado INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo_resultado TEXT NOT NULL UNIQUE
        CHECK (codigo_resultado IN (
            'NEGATIVO',
            'POSITIVO',
            'SOSPECHOSO',
            'AUSENTE',
            'NO AUTORIZADO',
            'NO QUISO',
            'NO_RECONOCIDO'
        )),
    es_resultado_valido INTEGER NOT NULL DEFAULT 0 CHECK (es_resultado_valido IN (0, 1)),
    descripcion TEXT
);

INSERT OR IGNORE INTO resultados (codigo_resultado, es_resultado_valido, descripcion) VALUES
    ('NEGATIVO', 1, 'Resultado negativo'),
    ('POSITIVO', 1, 'Resultado positivo'),
    ('SOSPECHOSO', 1, 'Resultado sospechoso; requiere seguimiento según protocolo'),
    ('AUSENTE', 0, 'Alumno ausente al momento del relevamiento'),
    ('NO AUTORIZADO', 0, 'Sin autorización para participar'),
    ('NO QUISO', 0, 'Alumno que no quiso participar'),
    ('NO_RECONOCIDO', 0, 'Valor no reconocido o vacío en origen');

-- 7. Catálogo de patologías (conserva la denominación original)
CREATE TABLE IF NOT EXISTS patologias (
    id_patologia INTEGER PRIMARY KEY AUTOINCREMENT,
    denominacion_original TEXT NOT NULL UNIQUE,
    denominacion_normalizada TEXT NOT NULL,
    creado_en TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

INSERT OR IGNORE INTO patologias (denominacion_original, denominacion_normalizada) VALUES
    ('Colelitiasis', 'colelitiasis'),
    ('Otras enfermedades del hígado', 'otras enfermedades del higado'),
    ('Agenesia renal y otras malformaciones hipoplásicas del riñón', 'agenesia renal y otras malformaciones hipoplasicas del rinon'),
    ('Enfermedad quística del riñón', 'enfermedad quistica del rinon'),
    ('Otras hidronefrosis y las no especificadas', 'otras hidronefrosis y las no especificadas'),
    ('Malformaciones congénitas del bazo', 'malformaciones congenitas del bazo'),
    ('Autismo en la niñez', 'autismo en la ninez'),
    ('Infección del hígado debida a Echinococcus granulosus', 'infeccion del higado debida a echinococcus granulosus'),
    ('Otras malformaciones congénitas del riñón', 'otras malformaciones congenitas del rinon'),
    ('Tumor benigno lipomatoso de piel y de tejido subcutáneo del tronco', 'tumor benigno lipomatoso de piel y de tejido subcutaneo del tronco');

-- 8. Registros individuales de catastro
CREATE TABLE IF NOT EXISTS registros_catastro (
    id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
    id_relevamiento INTEGER NOT NULL,
    id_alumno INTEGER NOT NULL,
    nro_registro TEXT,
    grado TEXT,
    id_resultado INTEGER NOT NULL,
    fecha_registro TEXT,
    observaciones TEXT,
    es_duplicado INTEGER NOT NULL DEFAULT 0 CHECK (es_duplicado IN (0, 1)),
    estado_calidad TEXT NOT NULL DEFAULT 'VALIDO'
        CHECK (estado_calidad IN ('VALIDO', 'OBSERVADO', 'INCOMPLETO')),
    creado_en TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CONSTRAINT fk_registros_relevamiento
        FOREIGN KEY (id_relevamiento) REFERENCES relevamientos (id_relevamiento)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_registros_alumno
        FOREIGN KEY (id_alumno) REFERENCES alumnos (id_alumno)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_registros_resultado
        FOREIGN KEY (id_resultado) REFERENCES resultados (id_resultado)
        ON UPDATE CASCADE ON DELETE RESTRICT
);

-- 9. Relación N:M entre registros de catastro y patologías (admite múltiples patologías por alumno)
CREATE TABLE IF NOT EXISTS registro_patologias (
    id_registro_patologia INTEGER PRIMARY KEY AUTOINCREMENT,
    id_registro INTEGER NOT NULL,
    id_patologia INTEGER NOT NULL,
    detalle_origen TEXT,
    CONSTRAINT fk_reg_pat_registro
        FOREIGN KEY (id_registro) REFERENCES registros_catastro (id_registro)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_reg_pat_patologia
        FOREIGN KEY (id_patologia) REFERENCES patologias (id_patologia)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT uq_registro_patologia UNIQUE (id_registro, id_patologia)
);

-- Índices para consultas históricas, comparativas anuales y cruces
CREATE INDEX IF NOT EXISTS idx_escuelas_localidad ON escuelas (id_localidad);
CREATE INDEX IF NOT EXISTS idx_relevamientos_escuela_anio ON relevamientos (id_escuela, anio_relevamiento, fecha_relevamiento);
CREATE INDEX IF NOT EXISTS idx_relevamientos_anio_periodo ON relevamientos (anio_relevamiento, periodo_relevamiento);
CREATE INDEX IF NOT EXISTS idx_alumnos_dni ON alumnos (dni);
CREATE INDEX IF NOT EXISTS idx_registros_relevamiento ON registros_catastro (id_relevamiento);
CREATE INDEX IF NOT EXISTS idx_registros_resultado ON registros_catastro (id_resultado);
CREATE INDEX IF NOT EXISTS idx_registros_calidad ON registros_catastro (estado_calidad, es_duplicado);
CREATE INDEX IF NOT EXISTS idx_reg_pat_patologia ON registro_patologias (id_patologia);

-- Vista analítica 1: Resumen por año, relevamiento, escuela, localidad y resultado (sin datos nominales)
CREATE VIEW IF NOT EXISTS vw_resumen_escuela_resultado AS
SELECT
    r.id_relevamiento,
    r.anio_relevamiento,
    r.periodo_relevamiento,
    r.fecha_relevamiento,
    l.id_localidad,
    l.nombre_localidad,
    e.id_escuela,
    e.numero_escuela,
    e.nombre_escuela,
    r.matricula_total,
    res.codigo_resultado,
    res.es_resultado_valido,
    COUNT(rc.id_registro) AS cantidad_registros,
    SUM(CASE WHEN rc.es_duplicado = 0 THEN 1 ELSE 0 END) AS cantidad_sin_duplicados
FROM relevamientos r
INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
INNER JOIN localidades l ON e.id_localidad = l.id_localidad
LEFT JOIN registros_catastro rc ON r.id_relevamiento = rc.id_relevamiento
LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
GROUP BY
    r.id_relevamiento,
    r.anio_relevamiento,
    r.periodo_relevamiento,
    r.fecha_relevamiento,
    l.id_localidad,
    l.nombre_localidad,
    e.id_escuela,
    e.numero_escuela,
    e.nombre_escuela,
    r.matricula_total,
    res.codigo_resultado,
    res.es_resultado_valido;

-- Vista analítica 2: Comparativa anual por escuela y año
CREATE VIEW IF NOT EXISTS vw_comparativa_anual_escuela AS
SELECT
    e.id_escuela,
    e.numero_escuela,
    e.nombre_escuela,
    l.nombre_localidad,
    r.anio_relevamiento,
    r.periodo_relevamiento,
    MAX(r.fecha_relevamiento) AS ultima_fecha_relevamiento,
    SUM(COALESCE(r.matricula_total, 0)) AS matricula_total,
    COUNT(rc.id_registro) AS total_registros,
    SUM(CASE WHEN res.codigo_resultado = 'POSITIVO' THEN 1 ELSE 0 END) AS positivos,
    SUM(CASE WHEN res.codigo_resultado = 'SOSPECHOSO' THEN 1 ELSE 0 END) AS sospechosos,
    SUM(CASE WHEN res.codigo_resultado = 'NEGATIVO' THEN 1 ELSE 0 END) AS negativos,
    SUM(CASE WHEN res.codigo_resultado = 'AUSENTE' THEN 1 ELSE 0 END) AS ausentes,
    SUM(CASE WHEN res.codigo_resultado = 'NO AUTORIZADO' THEN 1 ELSE 0 END) AS no_autorizados,
    SUM(CASE WHEN res.codigo_resultado = 'NO QUISO' THEN 1 ELSE 0 END) AS no_quiso
FROM relevamientos r
INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
INNER JOIN localidades l ON e.id_localidad = l.id_localidad
LEFT JOIN registros_catastro rc ON r.id_relevamiento = rc.id_relevamiento AND rc.es_duplicado = 0
LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
GROUP BY
    e.id_escuela,
    e.numero_escuela,
    e.nombre_escuela,
    l.nombre_localidad,
    r.anio_relevamiento,
    r.periodo_relevamiento;

-- Vista analítica 3: Resumen de patologías por año y relevamiento (sin datos nominales)
CREATE VIEW IF NOT EXISTS vw_resumen_patologias AS
SELECT
    r.id_relevamiento,
    r.anio_relevamiento,
    r.periodo_relevamiento,
    r.fecha_relevamiento,
    l.nombre_localidad,
    e.numero_escuela,
    e.nombre_escuela,
    p.id_patologia,
    p.denominacion_original,
    COUNT(rp.id_registro_patologia) AS total_patologias,
    COUNT(DISTINCT rc.id_alumno) AS alumnos_con_patologia
FROM registro_patologias rp
INNER JOIN patologias p ON rp.id_patologia = p.id_patologia
INNER JOIN registros_catastro rc ON rp.id_registro = rc.id_registro
INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
INNER JOIN localidades l ON e.id_localidad = l.id_localidad
GROUP BY
    r.id_relevamiento,
    r.anio_relevamiento,
    r.periodo_relevamiento,
    r.fecha_relevamiento,
    l.nombre_localidad,
    e.numero_escuela,
    e.nombre_escuela,
    p.id_patologia,
    p.denominacion_original;