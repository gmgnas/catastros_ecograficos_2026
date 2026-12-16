from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import sqlite3
import pandas as pd

from src.analytics.kpi_queries import (
    KNOWN_RESULT_CODES,
    calculate_age_at_survey,
    get_annual_comparison,
    get_estado_counts_por_relevamiento,
    get_general_kpis,
    get_negativos_por_escuela_directo,
    get_non_student_ultrasounds,
)

ALL_TRACKED_CODES = KNOWN_RESULT_CODES + (
    "AUSENTE",
    "AUS",
    "NO AUTORIZADO",
    "NO_AUTORIZADO",
    "SIN AUTORIZACION",
    "SIN AUTORIZACIÓN",
    "NO AUT",
    "NO QUISO",
    "NO_QUISO",
    "RECHAZO",
    "RECHAZÓ",
    "NO DESEA",
)

_NON_PATHOLOGY_DENOM_SQL = """
    TRIM(COALESCE(p.denominacion_original, '')) <> ''
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'CONTACTOS%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'CONTACTO%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'CONTROL%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'CONTROLES%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'FAMILIAR%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'ADULTO%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'DOCENTE%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE 'NO ESCOLAR%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE '% - ESC.%'
    AND UPPER(TRIM(COALESCE(p.denominacion_original, ''))) NOT LIKE '% - ESCUELA%'
"""


def _formatear_nombre_escuela(numero_escuela: object, nombre_escuela: object) -> str:
    num_str = str(numero_escuela or "").strip()
    nom_str = str(nombre_escuela or "").strip()

    nom_limpio = re.sub(r"\s*\(N[°º]?\s*\d+\)\s*$", "", nom_str, flags=re.IGNORECASE).strip()
    nom_limpio = re.sub(
        r"^ESCUELA\s+N[°º]?\s*\d+\s*[-–—:]\s*",
        "",
        nom_limpio,
        flags=re.IGNORECASE,
    ).strip()

    if num_str:
        return f"ESCUELA N° {num_str} - {nom_limpio}" if nom_limpio else f"ESCUELA N° {num_str}"
    return nom_limpio


def _clasificar_codigo(codigo: object) -> str:
    val = str(codigo or "").strip().upper()
    if val in ("NEGATIVO", "NEG"):
        return "NEGATIVO"
    if val in ("POSITIVO", "POS"):
        return "POSITIVO"
    if val in ("SOSPECHOSO", "SOSP"):
        return "SOSPECHOSO"
    if val in ("AUSENTE", "AUS"):
        return "AUSENTE"
    if val in ("NO AUTORIZADO", "NO_AUTORIZADO", "SIN AUTORIZACION", "SIN AUTORIZACIÓN", "NO AUT"):
        return "NO_AUTORIZADO"
    if val in ("NO QUISO", "NO_QUISO", "RECHAZO", "RECHAZÓ", "NO DESEA"):
        return "NO_QUISO"
    return val


def _strict_student_filter(cols: list[str]) -> str:
    clauses: list[str] = []
    if "es_alumno_escolar" in cols:
        clauses.append("COALESCE(rc.es_alumno_escolar, 1) = 1")
    if "categoria_no_alumno" in cols:
        clauses.append("COALESCE(TRIM(rc.categoria_no_alumno), '') = ''")
    if not clauses:
        return ""
    return " AND " + " AND ".join(clauses)


def _non_student_category_expr(cols: list[str]) -> str:
    raw_cat = (
        "UPPER(TRIM(COALESCE(rc.categoria_no_alumno, '')))"
        if "categoria_no_alumno" in cols
        else "''"
    )
    obs_txt = (
        "UPPER(TRIM(COALESCE(rc.observaciones, '')))" if "observaciones" in cols else "''"
    )
    src_expr = f"({raw_cat} || ' ' || {obs_txt})"
    title_expr = f"(UPPER(SUBSTR({raw_cat}, 1, 1)) || LOWER(SUBSTR({raw_cat}, 2)))"
    return f"""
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


def get_school_report_payload(db_path: Path, id_relevamiento: int) -> dict:
    with sqlite3.connect(db_path) as conn:
        cols = [c[1] for c in conn.execute("PRAGMA table_info(registros_catastro)").fetchall()]
        alumno_filter = _strict_student_filter(cols)
        dupl_filter = " AND COALESCE(rc.es_duplicado, 0) = 0 " if "es_duplicado" in cols else ""

        rel_row = pd.read_sql_query(
            """
            SELECT
                r.id_relevamiento,
                r.anio_relevamiento,
                r.periodo_relevamiento,
                r.fecha_relevamiento,
                COALESCE(r.matricula_total, 0) AS matricula_total,
                r.archivo_origen,
                r.hoja_origen,
                e.id_escuela,
                e.numero_escuela,
                e.nombre_escuela,
                l.nombre_localidad
            FROM relevamientos r
            INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
            INNER JOIN localidades l ON e.id_localidad = l.id_localidad
            WHERE r.id_relevamiento = ?
            """,
            conn,
            params=[id_relevamiento],
        )

        if rel_row.empty:
            raise ValueError(f"No existe id_relevamiento={id_relevamiento}")

        meta = rel_row.iloc[0].to_dict()
        meta["nombre_escuela_display"] = _formatear_nombre_escuela(
            meta.get("numero_escuela"), meta.get("nombre_escuela")
        )

        obs_col = "rc.observaciones" if "observaciones" in cols else "'' AS observaciones"
        reg_df = pd.read_sql_query(
            f"""
            SELECT
                rc.id_registro,
                rc.id_alumno,
                rc.grado,
                rc.es_duplicado,
                rc.estado_calidad,
                {obs_col},
                res.codigo_resultado,
                a.sexo,
                a.fecha_nacimiento
            FROM registros_catastro rc
            INNER JOIN resultados res ON rc.id_resultado = res.id_resultado
            LEFT JOIN alumnos a ON rc.id_alumno = a.id_alumno
            WHERE rc.id_relevamiento = ?
            {alumno_filter}
            """,
            conn,
            params=[id_relevamiento],
        )

        pat_df = pd.read_sql_query(
            f"""
            SELECT
                p.denominacion_original,
                COUNT(rp.id_registro_patologia) AS cantidad_patologias,
                COUNT(DISTINCT rc.id_alumno) AS alumnos_con_patologia
            FROM registro_patologias rp
            INNER JOIN patologias p ON rp.id_patologia = p.id_patologia
            INNER JOIN registros_catastro rc ON rp.id_registro = rc.id_registro
            WHERE rc.id_relevamiento = ?
            {alumno_filter}
            {dupl_filter}
            AND ({_NON_PATHOLOGY_DENOM_SQL})
            GROUP BY p.id_patologia, p.denominacion_original
            ORDER BY cantidad_patologias DESC, p.denominacion_original ASC
            """,
            conn,
            params=[id_relevamiento],
        )

        if "es_alumno_escolar" in cols:
            cat_expr = _non_student_category_expr(cols)
            no_esc_df = pd.read_sql_query(
                f"""
                SELECT
                    {cat_expr} AS caso,
                    COUNT(rc.id_registro) AS ecografias_realizadas
                FROM registros_catastro rc
                INNER JOIN resultados res ON rc.id_resultado = res.id_resultado
                WHERE rc.id_relevamiento = ?
                AND COALESCE(rc.es_alumno_escolar, 1) = 0
                AND COALESCE(rc.es_duplicado, 0) = 0
                AND UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('NEGATIVO', 'NEG', 'POSITIVO', 'POS', 'SOSPECHOSO', 'SOSP')
                GROUP BY {cat_expr}
                ORDER BY ecografias_realizadas DESC, caso ASC
                """,
                conn,
                params=[id_relevamiento],
            )
        else:
            no_esc_df = pd.DataFrame(columns=["caso", "ecografias_realizadas"])

        hist_esc_df = pd.read_sql_query(
            f"""
            SELECT
                r.anio_relevamiento,
                r.fecha_relevamiento,
                COALESCE(r.matricula_total, 0) AS matricula_total,
                SUM(CASE WHEN rc.es_duplicado = 0 AND UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('NEGATIVO','NEG','POSITIVO','POS','SOSPECHOSO','SOSP') THEN 1 ELSE 0 END) AS ecografias_realizadas,
                SUM(CASE WHEN rc.es_duplicado = 0 AND UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('POSITIVO','POS') THEN 1 ELSE 0 END) AS positivos,
                SUM(CASE WHEN rc.es_duplicado = 0 AND UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('NEGATIVO','NEG') THEN 1 ELSE 0 END) AS negativos,
                SUM(CASE WHEN rc.es_duplicado = 0 AND UPPER(TRIM(COALESCE(res.codigo_resultado, ''))) IN ('AUSENTE','AUS') THEN 1 ELSE 0 END) AS ausentes
            FROM relevamientos r
            LEFT JOIN registros_catastro rc ON r.id_relevamiento = rc.id_relevamiento {alumno_filter}
            LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
            WHERE r.id_escuela = ?
            GROUP BY r.id_relevamiento, r.anio_relevamiento, r.fecha_relevamiento, r.matricula_total
            ORDER BY r.anio_relevamiento ASC, r.fecha_relevamiento ASC
            """,
            conn,
            params=[int(meta["id_escuela"])],
        )

    if not reg_df.empty:
        reg_df = reg_df.copy()
        reg_df["codigo_norm"] = reg_df["codigo_resultado"].apply(_clasificar_codigo)
        valid_rows = reg_df[
            (reg_df["es_duplicado"] == 0)
            & (
                reg_df["codigo_norm"].isin(
                    {"NEGATIVO", "POSITIVO", "SOSPECHOSO", "AUSENTE", "NO_AUTORIZADO", "NO_QUISO"}
                )
            )
        ]
    else:
        valid_rows = reg_df

    counts = valid_rows["codigo_norm"].value_counts().to_dict() if not valid_rows.empty else {}
    negativos = int(counts.get("NEGATIVO", 0))
    positivos = int(counts.get("POSITIVO", 0))
    sospechosos = int(counts.get("SOSPECHOSO", 0))
    ausentes = int(counts.get("AUSENTE", 0))
    no_autorizados = int(counts.get("NO_AUTORIZADO", 0))
    no_quiso = int(counts.get("NO_QUISO", 0))

    if not valid_rows.empty:
        texto_extra = (
            valid_rows["observaciones"].fillna("").astype(str).str.upper()
            + " "
            + valid_rows["estado_calidad"].fillna("").astype(str).str.upper()
        )
        if ausentes == 0:
            ausentes = int(texto_extra.str.contains("AUSENTE", na=False).sum())
        if no_autorizados == 0:
            no_autorizados = int(
                texto_extra.str.contains("NO AUTORIZAD|SIN AUTORIZAC", regex=True, na=False).sum()
            )
        if no_quiso == 0:
            no_quiso = int(
                texto_extra.str.contains("NO QUISO|RECHAZ|NO DESEA", regex=True, na=False).sum()
            )

    total_ecografias = negativos + positivos + sospechosos
    total_estados = total_ecografias + ausentes + no_autorizados + no_quiso
    matricula_total = int(meta["matricula_total"])

    def pct(num: int, den: int) -> float | None:
        return round((num / den) * 100.0, 2) if den > 0 else None

    sexo_counts = (
        valid_rows["sexo"].fillna("NO_ESPECIFICADO").value_counts().to_dict()
        if not valid_rows.empty
        else {}
    )
    edades = [
        calculate_age_at_survey(fnac, meta["fecha_relevamiento"])
        for fnac in (valid_rows["fecha_nacimiento"].tolist() if not valid_rows.empty else [])
    ]
    edades_validas = [e for e in edades if e is not None]
    edad_promedio = round(sum(edades_validas) / len(edades_validas), 1) if edades_validas else None

    calidad_counts = (
        reg_df["estado_calidad"].fillna("VALIDO").value_counts().to_dict()
        if not reg_df.empty
        else {}
    )
    duplicados_count = int((reg_df["es_duplicado"] == 1).sum()) if not reg_df.empty else 0

    return {
        "metadata": meta,
        "kpis": {
            "relevados_matricula": matricula_total,
            "total_registros_resultado": int(len(valid_rows)),
            "ecografias_realizadas": total_ecografias,
            "negativos": negativos,
            "positivos": positivos,
            "sospechosos": sospechosos,
            "ausentes": ausentes,
            "no_autorizados": no_autorizados,
            "no_quiso": no_quiso,
            "total_estados": total_estados,
            "diferencia_matricula": matricula_total - total_estados,
            "pct_negativos_sobre_ecografias": pct(negativos, total_ecografias),
            "pct_positivos_sobre_ecografias": pct(positivos, total_ecografias),
            "pct_sospechosos_sobre_ecografias": pct(sospechosos, total_ecografias),
            "pct_ausentismo_sobre_relevados": pct(ausentes, matricula_total),
            "pct_no_autorizados_sobre_relevados": pct(no_autorizados, matricula_total),
            "pct_no_quiso_sobre_relevados": pct(no_quiso, matricula_total),
            "edad_promedio": edad_promedio,
            "cantidad_con_edad": len(edades_validas),
        },
        "sexo": sexo_counts,
        "patologias": pat_df.to_dict(orient="records"),
        "no_escolares_ecografias": no_esc_df.to_dict(orient="records"),
        "historico_escuela": hist_esc_df.to_dict(orient="records"),
        "calidad": {
            "total_filas_escolares": int(len(reg_df)),
            "validos": int(calidad_counts.get("VALIDO", 0)),
            "observados": int(calidad_counts.get("OBSERVADO", 0)),
            "incompletos": int(calidad_counts.get("INCOMPLETO", 0)),
            "duplicados": duplicados_count,
            "matricula_declarada": matricula_total,
            "diferencia_matricula_vs_filas": matricula_total - int(len(reg_df)),
        },
    }


def get_general_report_payload(db_path: Path, anio: int | None = None) -> dict:
    """Datos consolidados con universo escolar unificado (sin mapas que pisen conteos)."""
    kpis = get_general_kpis(db_path, anio=anio)
    no_escolares_df = get_non_student_ultrasounds(db_path, anio=anio)
    anual_df = get_annual_comparison(db_path)

    where_sql = " WHERE r.anio_relevamiento = ? " if anio is not None else ""
    params = [anio] if anio is not None else []

    with sqlite3.connect(db_path) as conn:
        cols = [c[1] for c in conn.execute("PRAGMA table_info(registros_catastro)").fetchall()]
        alumno_filter = _strict_student_filter(cols)
        dupl_filter = " AND COALESCE(rc.es_duplicado, 0) = 0 " if "es_duplicado" in cols else ""

        code_expr = "UPPER(TRIM(COALESCE(res.codigo_resultado, '')))"
        obs_expr = (
            "UPPER(TRIM(COALESCE(rc.observaciones, '')))" if "observaciones" in cols else "''"
        )
        cal_expr = (
            "UPPER(TRIM(COALESCE(rc.estado_calidad, '')))" if "estado_calidad" in cols else "''"
        )
        combined_text = f"({code_expr} || ' ' || {obs_expr} || ' ' || {cal_expr})"

        escuelas_df = pd.read_sql_query(
            f"""
            SELECT
                r.id_relevamiento,
                r.anio_relevamiento,
                r.fecha_relevamiento,
                l.nombre_localidad,
                e.numero_escuela,
                e.nombre_escuela,
                COALESCE(r.matricula_total, 0) AS matricula_total,
                SUM(CASE WHEN {code_expr} IN ('NEGATIVO','NEG') THEN 1 ELSE 0 END) AS negativos,
                SUM(CASE WHEN {code_expr} IN ('POSITIVO','POS') THEN 1 ELSE 0 END) AS positivos,
                SUM(CASE WHEN {code_expr} IN ('SOSPECHOSO','SOSP') THEN 1 ELSE 0 END) AS sospechosos,
                SUM(CASE WHEN {code_expr} IN ('NEGATIVO','NEG','POSITIVO','POS','SOSPECHOSO','SOSP') THEN 1 ELSE 0 END) AS ecografias_realizadas,
                SUM(
                    CASE
                        WHEN {code_expr} IN ('AUSENTE','AUS') OR {combined_text} LIKE '%AUSENTE%'
                        THEN 1 ELSE 0
                    END
                ) AS ausentes,
                SUM(
                    CASE
                        WHEN {code_expr} IN ('NO AUTORIZADO','NO_AUTORIZADO','SIN AUTORIZACION','SIN AUTORIZACIÓN','NO AUT')
                            OR {combined_text} LIKE '%NO AUTORIZAD%'
                            OR {combined_text} LIKE '%SIN AUTORIZAC%'
                        THEN 1 ELSE 0
                    END
                ) AS no_autorizados,
                SUM(
                    CASE
                        WHEN {code_expr} IN ('NO QUISO','NO_QUISO','RECHAZO','RECHAZÓ','NO DESEA')
                            OR {combined_text} LIKE '%NO QUISO%'
                            OR {combined_text} LIKE '%RECHAZ%'
                            OR {combined_text} LIKE '%NO DESEA%'
                        THEN 1 ELSE 0
                    END
                ) AS no_quiso
            FROM relevamientos r
            INNER JOIN escuelas e ON r.id_escuela = e.id_escuela
            INNER JOIN localidades l ON e.id_localidad = l.id_localidad
            LEFT JOIN registros_catastro rc ON r.id_relevamiento = rc.id_relevamiento
            LEFT JOIN resultados res ON rc.id_resultado = res.id_resultado
            {where_sql}
            {'AND' if where_sql else 'WHERE'} ({alumno_filter.lstrip(' AND ') if alumno_filter else '1=1'})
            {dupl_filter}
            GROUP BY
                r.id_relevamiento, r.anio_relevamiento, r.fecha_relevamiento,
                l.nombre_localidad, e.numero_escuela, e.nombre_escuela, r.matricula_total
            ORDER BY l.nombre_localidad ASC, CAST(e.numero_escuela AS INTEGER) ASC, e.numero_escuela ASC
            """,
            conn,
            params=params,
        )

        pat_df = pd.read_sql_query(
            f"""
            SELECT
                p.denominacion_original,
                COUNT(rp.id_registro_patologia) AS cantidad_patologias,
                COUNT(DISTINCT rc.id_alumno) AS alumnos_con_patologia
            FROM registro_patologias rp
            INNER JOIN patologias p ON rp.id_patologia = p.id_patologia
            INNER JOIN registros_catastro rc ON rp.id_registro = rc.id_registro
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            {where_sql if where_sql else " WHERE 1=1 "}
            {alumno_filter}
            {dupl_filter}
            AND ({_NON_PATHOLOGY_DENOM_SQL})
            GROUP BY p.id_patologia, p.denominacion_original
            ORDER BY cantidad_patologias DESC, p.denominacion_original ASC
            """,
            conn,
            params=params,
        )

        calidad_df = pd.read_sql_query(
            f"""
            SELECT
                rc.estado_calidad,
                SUM(CASE WHEN rc.es_duplicado = 1 THEN 1 ELSE 0 END) AS duplicados,
                COUNT(rc.id_registro) AS total_registros
            FROM registros_catastro rc
            INNER JOIN relevamientos r ON rc.id_relevamiento = r.id_relevamiento
            {where_sql if where_sql else " WHERE 1=1 "}
            {alumno_filter}
            GROUP BY rc.estado_calidad
            """,
            conn,
            params=params,
        )

    if not escuelas_df.empty:
        escuelas_df = escuelas_df.copy()
        escuelas_df["escuela_display"] = escuelas_df.apply(
            lambda row: _formatear_nombre_escuela(row["numero_escuela"], row["nombre_escuela"]),
            axis=1,
        )
        for col in (
            "negativos",
            "positivos",
            "sospechosos",
            "ecografias_realizadas",
            "ausentes",
            "no_autorizados",
            "no_quiso",
        ):
            escuelas_df[col] = escuelas_df[col].fillna(0).astype(int)
        escuelas_df["total_estados"] = (
            escuelas_df["ecografias_realizadas"]
            + escuelas_df["ausentes"]
            + escuelas_df["no_autorizados"]
            + escuelas_df["no_quiso"]
        )
        escuelas_df["diferencia_matricula"] = (
            escuelas_df["matricula_total"] - escuelas_df["total_estados"]
        )

    return {
        "generado_en": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "anio": anio,
        "kpis": kpis,
        "escuelas": escuelas_df.to_dict(orient="records"),
        "patologias": pat_df.to_dict(orient="records"),
        "no_escolares_ecografias": no_escolares_df.to_dict(orient="records"),
        "comparativa_anual": anual_df.to_dict(orient="records"),
        "calidad": calidad_df.to_dict(orient="records"),
    }