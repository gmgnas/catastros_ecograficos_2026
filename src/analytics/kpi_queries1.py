from __future__ import annotations

from pathlib import Path
import sqlite3
import pandas as pd

KNOWN_RESULT_CODES = ("NEGATIVO", "NEG", "POSITIVO", "POS", "SOSPECHOSO", "SOSP")
NEGATIVE_CODES = ("NEGATIVO", "NEG")
POSITIVE_CODES = ("POSITIVO", "POS")
SUSPICIOUS_CODES = ("SOSPECHOSO", "SOSP")
ABSENT_CODES = ("AUSENTE", "AUS")
NOT_AUTHORIZED_CODES = (
    "NO AUTORIZADO",
    "NO_AUTORIZADO",
    "SIN AUTORIZACION",
    "SIN AUTORIZACIÓN",
    "NO AUT",
)
REFUSED_CODES = ("NO QUISO", "NO_QUISO", "RECHAZO", "RECHAZÓ", "NO DESEA")
VALID_EXAM_CODES = KNOWN_RESULT_CODES

# Expresiones que identifican registros no patológicos (contactos, controles, familiares, adultos)
NON_PATHOLOGY_SQL_PREDICATE = """
    UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'CONTACTOS%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'CONTACTO%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'CONTROL%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'CONTROLES%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'FAMILIAR%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'ADULTO%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'DOCENTE%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE 'NO ESCOLAR%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE '% - ESC.%'
    AND UPPER(TRIM(COALESCE(p.nombre_patologia, ''))) NOT LIKE '% - ESCUELA%'
"""


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    """Devuelve el conjunto de columnas existentes en una tabla SQLite."""
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _build_year_filter(anio: int | None, alias: str = "r") -> tuple[str, list]:
    """Construye condición y parámetros para filtrar por año de relevamiento."""
    if anio is None:
        return "", []
    return f"{alias}.anio_relevamiento = ?", [anio]


def calculate_age_at_survey(
    fecha_nacimiento: str | None,
    fecha_relevamiento: str | None = None,
    anio_relevamiento: int | None = None,
) -> int | None:
    """Calcula la edad en años al momento del relevamiento a partir de fechas o año."""
    if not fecha_nacimiento:
        return None

    fn = pd.to_datetime(fecha_nacimiento, errors="coerce")
    if pd.isna(fn):
        return None

    ref_date = pd.to_datetime(fecha_relevamiento, errors="coerce") if fecha_relevamiento else pd.NaT
    if pd.isna(ref_date):
        if anio_relevamiento is not None:
            ref_date = pd.Timestamp(year=int(anio_relevamiento), month=7, day=1)
        else:
            ref_date = pd.Timestamp.today()

    edad = ref_date.year - fn.year - ((ref_date.month, ref_date.day) < (fn.month, fn.day))
    return int(edad) if edad >= 0 else None


def get_negativos_por_escuela_directo(db_path: Path, anio: int | None = None) -> pd.DataFrame:
    """
    Método alternativo: cuenta NEGATIVOS por escuela directamente sobre registros_catastro
    y resultados normalizando mayúsculas/espacios, sin excluir por duplicado ni es_alumno_escolar.
    """
    where_sql = " WHERE r.anio_relevamiento = ? " if anio is not None else ""
    params = [anio] if anio is not None else []

    query = f"""
        SELECT
            r.id_relevamiento,
            r.hoja_origen,
            e.numero_escuela,
            e.nombre_escuela,
            l.nombre_localidad,
            SUM(
                CASE
                    WHEN UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('NEGATIVO', 'NEG')
                    THEN 1 ELSE 0
                END
            ) AS negativos_directos
        FROM relevamientos r
        INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
        INNER JOIN localidades l ON e.id_localidad = l.id_localidad
        LEFT JOIN registros_catastro rc ON r.id_relevamiento = rc.id_relevamiento
        LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
        {where_sql}
        GROUP BY
            r.id_relevamiento, r.hoja_origen, e.numero_escuela, e.nombre_escuela, l.nombre_localidad
        ORDER BY CAST(e.numero_escuela AS INTEGER) ASC, e.numero_escuela ASC
    """
    with sqlite3.connect(db_path) as conn:
        return pd.read_sql_query(query, conn, params=params)


def auditar_negativos_escuelas(
    db_path: Path, numeros_escuela: list[str], anio: int | None = None
) -> pd.DataFrame:
    """Lista las filas de las escuelas indicadas para ver cuál está quedando afuera en el conteo estricto."""
    placeholders = ",".join("?" for _ in numeros_escuela)
    params: list = list(numeros_escuela)
    anio_sql = ""
    if anio is not None:
        anio_sql = " AND r.anio_relevamiento = ? "
        params.append(anio)

    with sqlite3.connect(db_path) as conn:
        cols = _table_columns(conn, "registros_catastro")
        col_dupl = "rc.es_duplicado" if "es_duplicado" in cols else "0 AS es_duplicado"
        col_esc = (
            "COALESCE(rc.es_alumno_escolar, 1) AS es_alumno_escolar"
            if "es_alumno_escolar" in cols
            else "1 AS es_alumno_escolar"
        )
        col_cat = (
            "rc.categoria_no_alumno"
            if "categoria_no_alumno" in cols
            else "NULL AS categoria_no_alumno"
        )

        query = f"""
            SELECT
                e.numero_escuela,
                r.hoja_origen,
                rc.nro_registro,
                a.dni,
                a.nombre_apellido,
                rc.grado,
                res.codigo_resultado,
                {col_dupl},
                {col_esc},
                {col_cat},
                rc.estado_calidad,
                rc.observaciones
            FROM registros_catastro rc
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
            INNER JOIN resultados res ON rc.id_resultado = res.id_resultado
            LEFT JOIN alumnos a ON rc.id_alumno = a.id_alumno
            WHERE TRIM(CAST(e.numero_escuela AS TEXT)) IN ({placeholders})
            {anio_sql}
            ORDER BY e.numero_escuela, rc.id_registro
        """
        return pd.read_sql_query(query, conn, params=params)


def get_estado_counts_por_relevamiento(db_path: Path, anio: int | None = None) -> pd.DataFrame:
    """Devuelve ausentes, no_autorizados y no_quiso por relevamiento en registros escolares no duplicados."""
    anio_cond, params = _build_year_filter(anio, "r")

    with sqlite3.connect(db_path) as conn:
        cols = _table_columns(conn, "registros_catastro")
        esc_cond = "COALESCE(rc.es_alumno_escolar, 1) = 1" if "es_alumno_escolar" in cols else "1=1"
        dupl_cond = "COALESCE(rc.es_duplicado, 0) = 0" if "es_duplicado" in cols else "1=1"

        code_expr = "UPPER(TRIM(COALESCE(res.codigo_resultado, '')))"
        obs_expr = (
            "UPPER(TRIM(COALESCE(rc.observaciones, '')))"
            if "observaciones" in cols
            else "''"
        )
        cal_expr = (
            "UPPER(TRIM(COALESCE(rc.estado_calidad, '')))"
            if "estado_calidad" in cols
            else "''"
        )
        combined_text = f"({code_expr} || ' ' || {obs_expr} || ' ' || {cal_expr})"

        conds = [c for c in [anio_cond, esc_cond, dupl_cond] if c]
        where_sql = f"WHERE {' AND '.join(conds)}" if conds else ""

        query = f"""
            SELECT
                r.id_relevamiento,
                SUM(
                    CASE
                        WHEN {code_expr} IN ('AUSENTE', 'AUS')
                            OR {combined_text} LIKE '%AUSENTE%'
                        THEN 1 ELSE 0
                    END
                ) AS ausentes,
                SUM(
                    CASE
                        WHEN {code_expr} IN ('NO AUTORIZADO', 'NO_AUTORIZADO', 'SIN AUTORIZACION', 'SIN AUTORIZACIÓN', 'NO AUT')
                            OR {combined_text} LIKE '%NO AUTORIZAD%'
                            OR {combined_text} LIKE '%SIN AUTORIZAC%'
                        THEN 1 ELSE 0
                    END
                ) AS no_autorizados,
                SUM(
                    CASE
                        WHEN {code_expr} IN ('NO QUISO', 'NO_QUISO', 'RECHAZO', 'RECHAZÓ', 'NO DESEA')
                            OR {combined_text} LIKE '%NO QUISO%'
                            OR {combined_text} LIKE '%RECHAZ%'
                            OR {combined_text} LIKE '%NO DESEA%'
                        THEN 1 ELSE 0
                    END
                ) AS no_quiso
            FROM registros_catastro rc
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
            {where_sql}
            GROUP BY r.id_relevamiento
        """
        return pd.read_sql_query(query, conn, params=params)


def get_general_kpis(db_path: Path, anio: int | None = None) -> dict:
    """KPIs consolidados de alumnos escolares utilizando el conteo directo de negativos."""
    anio_cond, params = _build_year_filter(anio, "r")
    where_rev = f"WHERE {anio_cond}" if anio_cond else ""

    with sqlite3.connect(db_path) as conn:
        cols = _table_columns(conn, "registros_catastro")
        esc_cond = "COALESCE(rc.es_alumno_escolar, 1) = 1" if "es_alumno_escolar" in cols else "1=1"
        dupl_cond = "COALESCE(rc.es_duplicado, 0) = 0" if "es_duplicado" in cols else "1=1"

        df_neg = get_negativos_por_escuela_directo(db_path, anio=anio)
        negativos = int(df_neg["negativos_directos"].sum()) if not df_neg.empty else 0

        df_est = get_estado_counts_por_relevamiento(db_path, anio=anio)
        ausentes = int(df_est["ausentes"].fillna(0).sum()) if not df_est.empty else 0
        no_autorizados = int(df_est["no_autorizados"].fillna(0).sum()) if not df_est.empty else 0
        no_quiso = int(df_est["no_quiso"].fillna(0).sum()) if not df_est.empty else 0

        rev_row = conn.execute(
            f"""
            SELECT
                COUNT(DISTINCT r.id_relevamiento) AS relevamientos_realizados,
                COUNT(DISTINCT r.id_escuela) AS escuelas_participantes,
                COALESCE(SUM(COALESCE(r.matricula_total, 0)), 0) AS total_alumnos_relevados
            FROM relevamientos r
            {where_rev}
            """,
            params,
        ).fetchone()

        res_conds = [c for c in [anio_cond, esc_cond, dupl_cond] if c]
        where_res = f"WHERE {' AND '.join(res_conds)}" if res_conds else ""

        res_row = conn.execute(
            f"""
            SELECT
                SUM(
                    CASE
                        WHEN UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('POSITIVO', 'POS')
                        THEN 1 ELSE 0
                    END
                ) AS positivos,
                SUM(
                    CASE
                        WHEN UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('SOSPECHOSO', 'SOSP')
                        THEN 1 ELSE 0
                    END
                ) AS sospechosos
            FROM registros_catastro rc
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            INNER JOIN resultados res ON rc.id_resultado = res.id_resultado
            {where_res}
            """,
            params,
        ).fetchone()

    positivos = int(res_row[0] or 0)
    sospechosos = int(res_row[1] or 0)
    total_ecografias = negativos + positivos + sospechosos
    matricula = int(rev_row[2] or 0)

    return {
        "relevamientos_realizados": int(rev_row[0] or 0),
        "escuelas_participantes": int(rev_row[1] or 0),
        "total_alumnos_relevados": matricula,
        "total_ecografias_realizadas": total_ecografias,
        "negativos": negativos,
        "positivos": positivos,
        "sospechosos": sospechosos,
        "ausentes": ausentes,
        "no_autorizados": no_autorizados,
        "no_quiso": no_quiso,
        "cobertura_pct": round((total_ecografias / matricula) * 100, 2) if matricula > 0 else 0.0,
    }


def get_non_student_ultrasounds(db_path: Path, anio: int | None = None) -> pd.DataFrame:
    """Devuelve todas las ecografías realizadas a personas no escolares, categorizadas."""
    anio_cond, params = _build_year_filter(anio, "r")

    with sqlite3.connect(db_path) as conn:
        cols = _table_columns(conn, "registros_catastro")
        if "es_alumno_escolar" not in cols:
            return pd.DataFrame(columns=["categoria_no_alumno", "ecografias_realizadas"])

        raw_cat = (
            "UPPER(TRIM(COALESCE(rc.categoria_no_alumno, '')))"
            if "categoria_no_alumno" in cols
            else "''"
        )
        obs_txt = (
            "UPPER(TRIM(COALESCE(rc.observaciones, '')))"
            if "observaciones" in cols
            else "''"
        )
        src_expr = f"({raw_cat} || ' ' || {obs_txt})"
        title_expr = f"(UPPER(SUBSTR({raw_cat}, 1, 1)) || LOWER(SUBSTR({raw_cat}, 2)))"

        cat_expr = f"""
            CASE
                WHEN {src_expr} LIKE '%CONTACT%' OR {src_expr} LIKE '%FAMILIAR%'
                    OR {src_expr} LIKE '%MADRE%' OR {src_expr} LIKE '%PADRE%' OR {src_expr} LIKE '%HERMAN%'
                THEN 'Familiar / Contacto'
                WHEN {src_expr} LIKE '%DOCENT%' OR {src_expr} LIKE '%MAESTR%'
                    OR {src_expr} LIKE '%DIRECT%' OR {src_expr} LIKE '%PORTER%' OR {src_expr} LIKE '%PERSONAL%'
                THEN 'Docente / Personal escolar'
                WHEN {src_expr} LIKE '%ADULT%' OR {src_expr} LIKE '%ACOMPA%' OR {src_expr} LIKE '%VECIN%'
                THEN 'Adulto / Acompañante'
                WHEN {raw_cat} <> '' THEN {title_expr}
                ELSE 'Otro no escolar'
            END
        """

        dupl_cond = "COALESCE(rc.es_duplicado, 0) = 0" if "es_duplicado" in cols else "1=1"
        exam_cond = (
            "UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) "
            "IN ('NEGATIVO', 'NEG', 'POSITIVO', 'POS', 'SOSPECHOSO', 'SOSP')"
        )
        conds = [c for c in [anio_cond, "COALESCE(rc.es_alumno_escolar, 1) = 0", dupl_cond, exam_cond] if c]
        where_sql = f"WHERE {' AND '.join(conds)}" if conds else ""

        query = f"""
            SELECT
                {cat_expr} AS categoria_no_alumno,
                COUNT(*) AS ecografias_realizadas
            FROM registros_catastro rc
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
            {where_sql}
            GROUP BY {cat_expr}
            ORDER BY ecografias_realizadas DESC, categoria_no_alumno ASC
        """
        return pd.read_sql_query(query, conn, params=params)


def get_kpis_por_escuela(db_path: Path, anio: int | None = None) -> pd.DataFrame:
    """Resumen de indicadores por escuela/relevamiento usando negativos directos y estados."""
    anio_cond, params = _build_year_filter(anio, "r")
    where_sql = f"WHERE {anio_cond}" if anio_cond else ""

    df_neg = get_negativos_por_escuela_directo(db_path, anio=anio)
    neg_map = (
        df_neg.set_index("id_relevamiento")["negativos_directos"].to_dict()
        if not df_neg.empty
        else {}
    )

    df_est = get_estado_counts_por_relevamiento(db_path, anio=anio)
    aus_map = (
        df_est.set_index("id_relevamiento")["ausentes"].to_dict()
        if not df_est.empty
        else {}
    )
    no_aut_map = (
        df_est.set_index("id_relevamiento")["no_autorizados"].to_dict()
        if not df_est.empty
        else {}
    )
    no_quiso_map = (
        df_est.set_index("id_relevamiento")["no_quiso"].to_dict()
        if not df_est.empty
        else {}
    )

    with sqlite3.connect(db_path) as conn:
        cols = _table_columns(conn, "registros_catastro")
        esc_cond = "AND COALESCE(rc.es_alumno_escolar, 1) = 1" if "es_alumno_escolar" in cols else ""
        dupl_cond = "AND COALESCE(rc.es_duplicado, 0) = 0" if "es_duplicado" in cols else ""

        query = f"""
            SELECT
                r.id_relevamiento,
                r.hoja_origen,
                r.anio_relevamiento,
                e.id_escuela,
                e.numero_escuela,
                e.nombre_escuela,
                l.nombre_localidad,
                COALESCE(r.matricula_total, 0) AS matricula_total,
                SUM(
                    CASE
                        WHEN UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('POSITIVO', 'POS')
                        {esc_cond} {dupl_cond}
                        THEN 1 ELSE 0
                    END
                ) AS positivos,
                SUM(
                    CASE
                        WHEN UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('SOSPECHOSO', 'SOSP')
                        {esc_cond} {dupl_cond}
                        THEN 1 ELSE 0
                    END
                ) AS sospechosos
            FROM relevamientos r
            INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
            INNER JOIN localidades l ON e.id_localidad = l.id_localidad
            LEFT JOIN registros_catastro rc ON r.id_relevamiento = rc.id_relevamiento
            LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
            {where_sql}
            GROUP BY
                r.id_relevamiento,
                r.hoja_origen,
                r.anio_relevamiento,
                e.id_escuela,
                e.numero_escuela,
                e.nombre_escuela,
                l.nombre_localidad,
                r.matricula_total
            ORDER BY CAST(e.numero_escuela AS INTEGER) ASC, e.numero_escuela ASC
        """
        df = pd.read_sql_query(query, conn, params=params)

    if df.empty:
        return df

    df["negativos"] = df["id_relevamiento"].map(neg_map).fillna(0).astype(int)
    df["positivos"] = df["positivos"].fillna(0).astype(int)
    df["sospechosos"] = df["sospechosos"].fillna(0).astype(int)
    df["ausentes"] = df["id_relevamiento"].map(aus_map).fillna(0).astype(int)
    df["no_autorizados"] = df["id_relevamiento"].map(no_aut_map).fillna(0).astype(int)
    df["no_quiso"] = df["id_relevamiento"].map(no_quiso_map).fillna(0).astype(int)
    df["total_ecografias"] = df["negativos"] + df["positivos"] + df["sospechosos"]
    df["cobertura_pct"] = df.apply(
        lambda row: round((row["total_ecografias"] / row["matricula_total"]) * 100, 2)
        if row["matricula_total"] > 0
        else 0.0,
        axis=1,
    )
    return df


def get_kpis_por_localidad(db_path: Path, anio: int | None = None) -> pd.DataFrame:
    """Agrega los KPIs escolares por localidad."""
    df_esc = get_kpis_por_escuela(db_path, anio=anio)
    if df_esc.empty:
        return pd.DataFrame(
            columns=[
                "nombre_localidad",
                "escuelas_participantes",
                "matricula_total",
                "negativos",
                "positivos",
                "sospechosos",
                "ausentes",
                "no_autorizados",
                "no_quiso",
                "total_ecografias",
                "cobertura_pct",
            ]
        )

    grouped = (
        df_esc.groupby("nombre_localidad", as_index=False)
        .agg(
            escuelas_participantes=("id_escuela", "nunique"),
            matricula_total=("matricula_total", "sum"),
            negativos=("negativos", "sum"),
            positivos=("positivos", "sum"),
            sospechosos=("sospechosos", "sum"),
            ausentes=("ausentes", "sum"),
            no_autorizados=("no_autorizados", "sum"),
            no_quiso=("no_quiso", "sum"),
            total_ecografias=("total_ecografias", "sum"),
        )
        .sort_values(by=["total_ecografias", "nombre_localidad"], ascending=[False, True])
    )
    grouped["cobertura_pct"] = grouped.apply(
        lambda row: round((row["total_ecografias"] / row["matricula_total"]) * 100, 2)
        if row["matricula_total"] > 0
        else 0.0,
        axis=1,
    )
    return grouped


def get_patologias_resumen(db_path: Path, anio: int | None = None) -> pd.DataFrame:
    """Devuelve el resumen de patologías detectadas exclusivamente en alumnos escolares."""
    anio_cond, params = _build_year_filter(anio, "r")

    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "registro_patologias" not in tables or "patologias" not in tables:
            return pd.DataFrame(columns=["patologia", "cantidad"])

        cols = _table_columns(conn, "registros_catastro")
        esc_cond = "COALESCE(rc.es_alumno_escolar, 1) = 1" if "es_alumno_escolar" in cols else "1=1"
        dupl_cond = "COALESCE(rc.es_duplicado, 0) = 0" if "es_duplicado" in cols else "1=1"
        non_empty_cond = "TRIM(COALESCE(p.nombre_patologia, '')) <> ''"

        conds = [
            c
            for c in [anio_cond, esc_cond, dupl_cond, non_empty_cond, f"({NON_PATHOLOGY_SQL_PREDICATE})"]
            if c
        ]
        where_sql = f"WHERE {' AND '.join(conds)}" if conds else ""

        query = f"""
            SELECT
                TRIM(p.nombre_patologia) AS patologia,
                COUNT(*) AS cantidad
            FROM registro_patologias rp
            INNER JOIN patologias p ON rp.id_patologia = p.id_patologia
            INNER JOIN registros_catastro rc ON rp.id_registro = rc.id_registro
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            {where_sql}
            GROUP BY TRIM(p.nombre_patologia)
            ORDER BY cantidad DESC, patologia ASC
        """
        return pd.read_sql_query(query, conn, params=params)


def get_annual_comparison(db_path: Path) -> pd.DataFrame:
    """Devuelve una tabla comparativa anual de relevamientos, escuelas, matrícula y ecografías."""
    with sqlite3.connect(db_path) as conn:
        years = [
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT anio_relevamiento
                FROM relevamientos
                WHERE anio_relevamiento IS NOT NULL
                ORDER BY anio_relevamiento ASC
                """
            ).fetchall()
        ]

    rows: list[dict] = []
    for year in years:
        kpi = get_general_kpis(db_path, anio=int(year))
        rows.append(
            {
                "anio_relevamiento": int(year),
                "relevamientos_realizados": kpi["relevamientos_realizados"],
                "escuelas_participantes": kpi["escuelas_participantes"],
                "total_alumnos_relevados": kpi["total_alumnos_relevados"],
                "total_ecografias_realizadas": kpi["total_ecografias_realizadas"],
                "negativos": kpi["negativos"],
                "positivos": kpi["positivos"],
                "sospechosos": kpi["sospechosos"],
                "ausentes": kpi["ausentes"],
                "no_autorizados": kpi["no_autorizados"],
                "no_quiso": kpi["no_quiso"],
                "cobertura_pct": kpi["cobertura_pct"],
            }
        )

    if not rows:
        return pd.DataFrame(
            columns=[
                "anio_relevamiento",
                "relevamientos_realizados",
                "escuelas_participantes",
                "total_alumnos_relevados",
                "total_ecografias_realizadas",
                "negativos",
                "positivos",
                "sospechosos",
                "ausentes",
                "no_autorizados",
                "no_quiso",
                "cobertura_pct",
            ]
        )

    return pd.DataFrame(rows)