from __future__ import annotations

import hashlib
from pathlib import Path
import sqlite3
import unicodedata


def _norm_pat(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(plain.lower().strip().split())


def compute_file_hash(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _delete_relevamiento(cur: sqlite3.Cursor, id_relevamiento: int) -> None:
    """Elimina un relevamiento y sus registros/patologías asociadas para re-insertarlo limpio."""
    cur.execute(
        """
        DELETE FROM registro_patologias
        WHERE id_registro IN (
            SELECT id_registro FROM registros_catastro WHERE id_relevamiento = ?
        )
        """,
        (id_relevamiento,),
    )
    cur.execute(
        "DELETE FROM registros_catastro WHERE id_relevamiento = ?",
        (id_relevamiento,),
    )
    cur.execute(
        "DELETE FROM relevamientos WHERE id_relevamiento = ?",
        (id_relevamiento,),
    )


def load_to_sqlite(
    db_path: Path,
    excel_path: Path,
    validated_sheets: list[dict],
    total_issues: int,
) -> dict:
    """Carga en SQLite reemplazando relevamientos previos si ya existían para reflejar cambios del Excel."""
    file_hash = compute_file_hash(excel_path)
    total_hojas = len(validated_sheets)
    total_leidos = sum(len(s["rows"]) for s in validated_sheets)
    total_validos = sum(
        1
        for s in validated_sheets
        for r in s["rows"]
        if r.get("es_alumno_escolar", 1) == 1 and r.get("estado_calidad") == "VALIDO"
    )

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        cur = conn.cursor()

        cols = [c[1] for c in cur.execute("PRAGMA table_info(registros_catastro)").fetchall()]
        if "es_alumno_escolar" not in cols:
            cur.execute(
                "ALTER TABLE registros_catastro ADD COLUMN es_alumno_escolar INTEGER NOT NULL DEFAULT 1"
            )
        if "categoria_no_alumno" not in cols:
            cur.execute(
                "ALTER TABLE registros_catastro ADD COLUMN categoria_no_alumno TEXT"
            )

        cur.execute(
            """
            INSERT INTO historial_procesamiento (
                archivo_excel, hash_archivo, total_hojas,
                registros_leidos, registros_validos, errores_detectados, estado
            ) VALUES (?, ?, ?, ?, ?, ?, 'INICIADO')
            """,
            (excel_path.name, file_hash, total_hojas, total_leidos, total_validos, total_issues),
        )
        id_corrida = cur.lastrowid

        relevamientos_insertados = 0
        relevamientos_reemplazados = 0
        registros_insertados = 0

        for sheet in validated_sheets:
            if sheet.get("error_estructura"):
                continue

            meta = sheet["metadata"]
            localidad = meta["localidad"]
            num_escuela = meta["numero_escuela"]
            nom_escuela = meta["nombre_escuela"]
            fecha_rel = meta["fecha_relevamiento"]
            anio_rel = meta["anio_relevamiento"]
            periodo_rel = meta["periodo_relevamiento"]
            matricula = meta["matricula_total"]
            hoja = meta["hoja_origen"]

            cur.execute("INSERT OR IGNORE INTO localidades (nombre_localidad) VALUES (?)", (localidad,))
            cur.execute("SELECT id_localidad FROM localidades WHERE nombre_localidad = ?", (localidad,))
            id_localidad = cur.fetchone()[0]

            cur.execute(
                """
                INSERT OR IGNORE INTO escuelas (numero_escuela, nombre_escuela, id_localidad)
                VALUES (?, ?, ?)
                """,
                (num_escuela, nom_escuela, id_localidad),
            )
            cur.execute(
                "SELECT id_escuela FROM escuelas WHERE numero_escuela = ? AND id_localidad = ?",
                (num_escuela, id_localidad),
            )
            id_escuela = cur.fetchone()[0]

            prev_ids = [
                r[0]
                for r in cur.execute(
                    """
                    SELECT DISTINCT id_relevamiento
                    FROM relevamientos
                    WHERE id_escuela = ?
                      AND (
                          hoja_origen = ?
                          OR (fecha_relevamiento IS ? AND hoja_origen = ?)
                      )
                    """,
                    (id_escuela, hoja, fecha_rel, hoja),
                ).fetchall()
            ]
            for prev_id in prev_ids:
                _delete_relevamiento(cur, int(prev_id))
                relevamientos_reemplazados += 1

            cur.execute(
                """
                INSERT INTO relevamientos (
                    id_escuela, id_corrida, fecha_relevamiento,
                    anio_relevamiento, periodo_relevamiento, matricula_total,
                    archivo_origen, hoja_origen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    id_escuela, id_corrida, fecha_rel,
                    anio_rel, periodo_rel, matricula,
                    excel_path.name, hoja,
                ),
            )
            id_relevamiento = cur.lastrowid
            relevamientos_insertados += 1

            for row in sheet["rows"]:
                dni = row.get("dni")
                nombre = row.get("nombre_apellido")
                fnac = row.get("fecha_nacimiento")
                sexo = row.get("sexo", "NO_ESPECIFICADO")
                es_alumno = row.get("es_alumno_escolar", 1)
                cat_no_alumno = row.get("categoria_no_alumno")

                id_alumno = None
                if dni:
                    cur.execute("SELECT id_alumno FROM alumnos WHERE dni = ?", (dni,))
                    found = cur.fetchone()
                    if found:
                        id_alumno = found[0]
                        cur.execute(
                            """
                            UPDATE alumnos
                            SET nombre_apellido = COALESCE(?, nombre_apellido),
                                fecha_nacimiento = COALESCE(?, fecha_nacimiento),
                                sexo = COALESCE(?, sexo),
                                id_escuela = ?
                            WHERE id_alumno = ?
                            """,
                            (nombre, fnac, sexo, id_escuela, id_alumno),
                        )

                if id_alumno is None:
                    cur.execute(
                        """
                        INSERT INTO alumnos (dni, nombre_apellido, fecha_nacimiento, sexo, id_escuela)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (dni, nombre, fnac, sexo, id_escuela),
                    )
                    id_alumno = cur.lastrowid

                cur.execute(
                    "SELECT id_resultado FROM resultados WHERE codigo_resultado = ?",
                    (row["resultado"],),
                )
                id_resultado = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO registros_catastro (
                        id_relevamiento, id_alumno, nro_registro, grado,
                        id_resultado, fecha_registro, observaciones,
                        es_duplicado, es_alumno_escolar, categoria_no_alumno, estado_calidad
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        id_relevamiento,
                        id_alumno,
                        row.get("nro_registro"),
                        row.get("grado"),
                        id_resultado,
                        row.get("fecha_registro"),
                        row.get("observaciones"),
                        row.get("es_duplicado", 0),
                        es_alumno,
                        cat_no_alumno,
                        row.get("estado_calidad", "VALIDO"),
                    ),
                )
                id_registro = cur.lastrowid
                registros_insertados += 1

                for pat_orig in row.get("patologias_originales", []):
                    pat_norm = _norm_pat(pat_orig)
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO patologias (denominacion_original, denominacion_normalizada)
                        VALUES (?, ?)
                        """,
                        (pat_orig, pat_norm),
                    )
                    cur.execute(
                        "SELECT id_patologia FROM patologias WHERE denominacion_original = ?",
                        (pat_orig,),
                    )
                    id_patologia = cur.fetchone()[0]
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO registro_patologias (id_registro, id_patologia, detalle_origen)
                        VALUES (?, ?, ?)
                        """,
                        (id_registro, id_patologia, pat_orig),
                    )

        estado_final = "COMPLETADO_CON_OBSERVACIONES" if total_issues > 0 else "COMPLETADO"
        cur.execute(
            "UPDATE historial_procesamiento SET estado = ? WHERE id_corrida = ?",
            (estado_final, id_corrida),
        )
        conn.commit()

    return {
        "id_corrida": id_corrida,
        "estado": estado_final,
        "relevamientos_insertados": relevamientos_insertados,
        "relevamientos_reemplazados": relevamientos_reemplazados,
        "relevamientos_omitidos_por_duplicado": 0,
        "registros_insertados": registros_insertados,
    }