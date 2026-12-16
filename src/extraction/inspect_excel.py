from __future__ import annotations

import argparse
from pathlib import Path
import unicodedata
import openpyxl


KEYWORDS = (
    "localidad",
    "escuela",
    "fecha",
    "matricula",
    "dni",
    "nombre",
    "resultado",
    "patologia",
)


def normalize_text(value: object) -> str:
    """Normaliza texto a minúsculas y sin tildes para buscar etiquetas y encabezados."""
    if value is None:
        return ""
    text = str(value).strip().lower()
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def inspect_workbook(file_path: Path) -> None:
    if not file_path.exists():
        raise FileNotFoundError(f"No se encontró el archivo: {file_path}")

    wb = openpyxl.load_workbook(file_path, data_only=True)
    print(f"=== ARCHIVO: {file_path} ===")
    print(f"Hojas ({len(wb.sheetnames)}): {wb.sheetnames}\n")

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        non_empty_rows: set[int] = set()
        non_empty_cols: set[int] = set()
        matches_by_row: dict[int, list[str]] = {}

        for row_idx in range(1, ws.max_row + 1):
            for col_idx in range(1, ws.max_column + 1):
                cell_val = ws.cell(row=row_idx, column=col_idx).value
                if cell_val is not None and str(cell_val).strip() != "":
                    non_empty_rows.add(row_idx)
                    non_empty_cols.add(col_idx)

                    norm_val = normalize_text(cell_val)
                    matched_keywords = [kw for kw in KEYWORDS if kw in norm_val]
                    if matched_keywords:
                        col_letter = openpyxl.utils.get_column_letter(col_idx)
                        label = f"{col_letter}{row_idx} ({str(cell_val).strip()}) -> {', '.join(matched_keywords)}"
                        matches_by_row.setdefault(row_idx, []).append(label)

        merged_ranges = [str(rng) for rng in ws.merged_cells.ranges]

        print(f"--- Hoja: '{sheet_name}' ---")
        print(f"  Filas no vacías: {len(non_empty_rows)} (rango detectado: 1..{ws.max_row})")
        print(f"  Columnas no vacías: {len(non_empty_cols)} (rango detectado: 1..{ws.max_column})")
        print(f"  Celdas combinadas ({len(merged_ranges)}): {merged_ranges if merged_ranges else 'Ninguna'}")

        if matches_by_row:
            print("  Coincidencias de campos clave / encabezados:")
            for row_idx in sorted(matches_by_row):
                print(f"    Fila {row_idx}: " + " | ".join(matches_by_row[row_idx]))
        else:
            print("  Coincidencias de campos clave / encabezados: Ninguna")
        print()

    wb.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspecciona hojas, celdas combinadas y filas clave en planillas Excel."
    )
    parser.add_argument(
        "archivo",
        nargs="?",
        help="Ruta al archivo .xlsx (si se omite, toma el primer .xlsx en data/input)",
    )
    args = parser.parse_args()

    if args.archivo:
        target = Path(args.archivo)
    else:
        input_dir = Path("data/input")
        xlsx_files = sorted(input_dir.glob("*.xlsx"))
        if not xlsx_files:
            raise FileNotFoundError(
                "No se pasó un archivo y no hay archivos .xlsx en data/input"
            )
        target = xlsx_files[0]

    inspect_workbook(target)


if __name__ == "__main__":
    main()
