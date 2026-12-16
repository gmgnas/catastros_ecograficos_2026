from __future__ import annotations
from pathlib import Path
import re
import unicodedata
import openpyxl


HEADER_KEYWORDS = {"dni", "nombre", "apellido", "resultado", "grado", "sexo", "patolog"}
STOP_KEYWORDS = ("total", "resumen", "porcentaje", "observaciones generales", "firma", "subtotal")
IGNORED_SHEETS = {"validacion", "validaciones", "control", "resumen general", "estadisticas"}


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _norm_label(val) -> str:
    if val is None:
        return ""
    s = _strip_accents(str(val)).lower().strip()
    return re.sub(r"\s+", " ", s)


def _expand_merged_values(ws) -> list[list]:
    """Construye una matriz de valores propagando el valor superior-izquierdo en celdas combinadas."""
    max_r, max_c = ws.max_row, ws.max_column
    grid = [[ws.cell(r, c).value for c in range(1, max_c + 1)] for r in range(1, max_r + 1)]

    for merged_range in ws.merged_cells.ranges:
        top_val = ws.cell(merged_range.min_row, merged_range.min_col).value
        for r in range(merged_range.min_row, merged_range.max_row + 1):
            for c in range(merged_range.min_col, merged_range.max_col + 1):
                grid[r - 1][c - 1] = top_val
    return grid


def _find_table_header_row(grid: list[list]) -> int | None:
    """Detecta la fila donde comienzan los encabezados de la tabla nominal de alumnos."""
    best_row = None
    best_score = 0
    for idx, row in enumerate(grid):
        tokens = [_norm_label(cell) for cell in row if cell is not None]
        score = sum(
            1
            for tok in tokens
            if any(kw in tok for kw in HEADER_KEYWORDS)
        )
        if score >= 3 and score > best_score:
            best_score = score
            best_row = idx
    return best_row


def _find_dni_column_index(headers: list[str]) -> int | None:
    """Localiza el índice de la columna correspondiente al DNI."""
    for idx, h in enumerate(headers):
        norm_h = _norm_label(h)
        if "dni" in norm_h or "documento" in norm_h:
            return idx
    return None


def _has_dni(row: list, dni_idx: int | None) -> bool:
    """Verifica si la fila posee un número de DNI informado."""
    if dni_idx is None or dni_idx >= len(row):
        return False
    val = row[dni_idx]
    if val is None:
        return False
    raw = str(val).strip()
    if raw.endswith(".0"):
        raw = raw[:-2]
    digits = re.sub(r"\D", "", raw)
    return len(digits) > 0


def _extract_metadata(grid: list[list], header_row_idx: int, sheet_name: str) -> dict:
    """Extrae localidad, número/nombre de escuela, fecha de relevamiento y matrícula total."""
    meta = {
        "localidad": None,
        "numero_escuela": None,
        "nombre_escuela": sheet_name.strip(),
        "fecha_relevamiento_raw": None,
        "matricula_raw": None,
    }

    search_limit = header_row_idx if header_row_idx is not None else len(grid)
    for r_idx in range(search_limit):
        row = grid[r_idx]
        for c_idx, cell in enumerate(row):
            label = _norm_label(cell)
            if not label:
                continue

            next_val = None
            for offset in range(1, 4):
                if c_idx + offset < len(row) and row[c_idx + offset] is not None:
                    candidate = str(row[c_idx + offset]).strip()
                    if candidate and _norm_label(candidate) != label:
                        next_val = row[c_idx + offset]
                        break

            inline_val = None
            if ":" in str(cell):
                after = str(cell).split(":", 1)[1].strip()
                if after:
                    inline_val = after

            val = inline_val if inline_val is not None else next_val

            if "localidad" in label and meta["localidad"] is None and val is not None:
                meta["localidad"] = str(val).strip()
            elif ("escuela" in label or "establecimiento" in label) and meta["numero_escuela"] is None and val is not None:
                raw_esc = str(val).strip()
                meta["nombre_escuela"] = raw_esc
                nums = re.findall(r"\d+", raw_esc)
                meta["numero_escuela"] = nums[0] if nums else raw_esc
            elif "fecha" in label and meta["fecha_relevamiento_raw"] is None and val is not None:
                meta["fecha_relevamiento_raw"] = val
            elif "matricula" in label and meta["matricula_raw"] is None and val is not None:
                meta["matricula_raw"] = val

    if not meta["numero_escuela"]:
        nums = re.findall(r"\d+", sheet_name)
        meta["numero_escuela"] = nums[0] if nums else sheet_name.strip()

    return meta


def _is_summary_or_empty_row(row: list) -> bool:
    non_empty = [str(v).strip() for v in row if v is not None and str(v).strip() != ""]
    if not non_empty:
        return True
    first_norm = _norm_label(non_empty[0])
    if any(first_norm.startswith(kw) or first_norm == kw for kw in STOP_KEYWORDS):
        return True
    if len(non_empty) <= 2 and all(re.fullmatch(r"[\d.,%]+", x) for x in non_empty):
        return True
    return False


def extract_workbook(excel_path: Path) -> list[dict]:
    """Lee las hojas de escuelas del Excel y omite hojas de control como VALIDACION."""
    if not excel_path.exists():
        raise FileNotFoundError(f"No se encontró el archivo Excel: {excel_path}")

    wb = openpyxl.load_workbook(excel_path, data_only=True)
    extracted_sheets = []

    for sheet_name in wb.sheetnames:
        if _norm_label(sheet_name) in IGNORED_SHEETS:
            continue

        ws = wb[sheet_name]
        grid = _expand_merged_values(ws)
        header_idx = _find_table_header_row(grid)
        meta = _extract_metadata(grid, header_idx, sheet_name)

        if header_idx is None:
            extracted_sheets.append({
                "hoja_origen": sheet_name,
                "metadata": meta,
                "headers": [],
                "rows": [],
                "filas_sin_dni": 0,
                "error_estructura": "No se detectó fila de encabezados de alumnos en la hoja.",
            })
            continue

        raw_headers = [
            str(c).strip() if c is not None and str(c).strip() != "" else f"col_{i}"
            for i, c in enumerate(grid[header_idx])
        ]
        dni_idx = _find_dni_column_index(raw_headers)

        records = []
        filas_sin_dni = 0

        for r_idx in range(header_idx + 1, len(grid)):
            row = grid[r_idx]
            if _is_summary_or_empty_row(row):
                continue
            if not _has_dni(row, dni_idx):
                filas_sin_dni += 1
                continue

            row_dict = {
                raw_headers[c_idx]: (row[c_idx] if c_idx < len(row) else None)
                for c_idx in range(len(raw_headers))
            }
            row_dict["_fila_excel"] = r_idx + 1
            records.append(row_dict)

        extracted_sheets.append({
            "hoja_origen": sheet_name,
            "metadata": meta,
            "headers": raw_headers,
            "rows": records,
            "filas_sin_dni": filas_sin_dni,
            "error_estructura": None,
        })

    return extracted_sheets