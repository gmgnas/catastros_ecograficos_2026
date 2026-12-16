from __future__ import annotations
from datetime import datetime
from pathlib import Path
import pandas as pd


KNOWN_RESULT_CODES = {
    "NEGATIVO",
    "POSITIVO",
    "SOSPECHOSO",
    "AUSENTE",
    "NO AUTORIZADO",
    "NO QUISO",
}


def validate_transformed_sheets(transformed_sheets: list[dict], output_dir: Path) -> tuple[list[dict], Path]:
    """Valida calidad de datos contando como relevados los registros con RESULTADO reconocido."""
    output_dir.mkdir(parents=True, exist_ok=True)
    issues = []

    for sheet in transformed_sheets:
        meta = sheet["metadata"]
        hoja = meta["hoja_origen"]
        escuela = meta["nombre_escuela"]
        fecha_rel = meta["fecha_relevamiento"]

        if sheet.get("error_estructura"):
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "ESTRUCTURA_HOJA",
                "severidad": "ERROR",
                "detalle": sheet["error_estructura"],
            })
            continue

        if meta.get("fecha_relevamiento_inferida"):
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "FECHA_RELEVAMIENTO_INFERIDA",
                "severidad": "OBSERVACION",
                "detalle": f"No se halló fecha válida en cabecera; se asignó {fecha_rel}.",
            })

        filas_sin_dni = sheet.get("filas_sin_dni", 0)
        if filas_sin_dni > 0:
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "FILAS_SIN_DNI_EXCLUIDAS_DEL_CONTEO",
                "severidad": "OBSERVACION",
                "detalle": f"Se excluyeron {filas_sin_dni} fila(s) sin DNI (adultos/familiares/controles) del conteo de alumnos.",
            })

        rows = sheet["rows"]
        registros_con_resultado = [r for r in rows if r.get("resultado") in KNOWN_RESULT_CODES]
        registros_sin_resultado = len(rows) - len(registros_con_resultado)

        if len(rows) > 0 and len(registros_con_resultado) == 0:
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "ESCUELA_SIN_CATASTRO_REALIZADO",
                "severidad": "OBSERVACION",
                "detalle": "La hoja contiene alumnos cargados pero no registra resultados de catastro realizados.",
            })
        elif registros_sin_resultado > 0:
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "REGISTROS_SIN_RESULTADO_CATASTRO",
                "severidad": "OBSERVACION",
                "detalle": f"{registros_sin_resultado} fila(s) con DNI no tienen RESULTADO de catastro cargado.",
            })

        matricula = meta.get("matricula_total")
        total_catastrados = len(registros_con_resultado)

        if matricula is None:
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "MATRICULA_FALTANTE",
                "severidad": "OBSERVACION",
                "detalle": "La hoja no informa matrícula total en la cabecera.",
            })
        elif matricula != total_catastrados:
            issues.append({
                "hoja": hoja,
                "escuela": escuela,
                "fila_excel": None,
                "dni": None,
                "tipo_incidencia": "DIFERENCIA_MATRICULA_REGISTROS",
                "severidad": "OBSERVACION",
                "detalle": f"Matrícula declarada ({matricula}) difiere de alumnos con resultado de catastro ({total_catastrados}).",
            })

        seen_keys = set()
        for row in rows:
            fila = row.get("_fila_excel")
            dni = row.get("dni")
            nombre = row.get("nombre_apellido")
            fnac = row.get("fecha_nacimiento")
            resultado = row.get("resultado")
            row_issues = []

            if not nombre:
                row_issues.append(("NOMBRE_FALTANTE", "INCOMPLETO", "Registro con DNI pero sin nombre y apellido."))

            if not dni:
                row_issues.append(("DNI_FALTANTE", "INCOMPLETO", "Registro sin DNI."))
            elif not (7 <= len(dni) <= 8):
                row_issues.append(("DNI_LONGITUD_ATIPICA", "OBSERVADO", f"DNI con longitud atípica ({dni})."))

            if row.get("_fecha_nac_raw") is not None and fnac is None:
                row_issues.append(("FECHA_NACIMIENTO_INVALIDA", "OBSERVADO", f"Fecha de nacimiento inválida: {row.get('_fecha_nac_raw')}."))
            elif fnac and fnac > fecha_rel:
                row_issues.append(("FECHA_NACIMIENTO_POSTERIOR", "OBSERVADO", f"Nacimiento ({fnac}) posterior al relevamiento ({fecha_rel})."))

            if resultado not in KNOWN_RESULT_CODES:
                row_issues.append(("RESULTADO_NO_RECONOCIDO", "OBSERVADO", f"Resultado faltante o no reconocido en origen: '{row.get('resultado_original')}'."))

            dup_key = ("DNI", dni) if dni else ("NOMBRE_FNAC", (nombre or "").upper(), fnac or "")
            if (dni or nombre) and dup_key in seen_keys:
                row["es_duplicado"] = 1
                row_issues.append(("REGISTRO_DUPLICADO", "OBSERVADO", f"Posible registro duplicado en la misma hoja (clave: {dup_key[1]})."))
            else:
                row["es_duplicado"] = 0
                if dni or nombre:
                    seen_keys.add(dup_key)

            if any(sev == "INCOMPLETO" for _, sev, _ in row_issues):
                row["estado_calidad"] = "INCOMPLETO"
            elif row_issues:
                row["estado_calidad"] = "OBSERVADO"
            else:
                row["estado_calidad"] = "VALIDO"

            for tipo, sev, det in row_issues:
                issues.append({
                    "hoja": hoja,
                    "escuela": escuela,
                    "fila_excel": fila,
                    "dni": dni,
                    "tipo_incidencia": tipo,
                    "severidad": sev,
                    "detalle": det,
                })

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = output_dir / f"observaciones_errores_{timestamp}.csv"
    df_issues = pd.DataFrame(
        issues,
        columns=["hoja", "escuela", "fila_excel", "dni", "tipo_incidencia", "severidad", "detalle"],
    )
    df_issues.to_csv(report_path, index=False, encoding="utf-8-sig")

    return transformed_sheets, report_path