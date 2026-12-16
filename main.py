from pathlib import Path
import pandas as pd
from src.database.init_db import get_project_root, init_database
from src.database.loader import load_to_sqlite
from src.extraction.excel_extractor import extract_workbook
from src.transformation.cleaner import transform_sheet_block
from src.validation.validator import validate_transformed_sheets


def run_etl(excel_filename: str = "CATASTROS ECOG. 2026.xlsx") -> None:
    root = get_project_root()
    db_path = init_database(root / "db" / "catastros.db")
    excel_path = root / "data" / "input" / excel_filename
    output_dir = root / "data" / "output"

    print(f"[1/4] Extrayendo hojas desde: {excel_path.name}")
    raw_sheets = extract_workbook(excel_path)

    print(f"[2/4] Limpiando y normalizando {len(raw_sheets)} hojas...")
    transformed = [transform_sheet_block(s, default_year=2026) for s in raw_sheets]

    print("[3/4] Validando calidad de datos...")
    validated, issues_csv = validate_transformed_sheets(transformed, output_dir)
    issues_count = len(pd.read_csv(issues_csv))

    print("[4/4] Cargando datos en SQLite (modo idempotente)...")
    summary = load_to_sqlite(db_path, excel_path, validated, issues_count)

    print("\n--- RESUMEN DE EJECUCIÓN ETL ---")
    print(f"Corrida ID: {summary['id_corrida']} | Estado: {summary['estado']}")
    print(f"Relevamientos nuevos insertados: {summary['relevamientos_insertados']}")
    print(f"Relevamientos omitidos (ya cargados): {summary['relevamientos_omitidos_por_duplicado']}")
    print(f"Registros de alumnos insertados: {summary['registros_insertados']}")
    print(f"Observaciones/errores detectados: {issues_count}")
    print(f"Archivo de observaciones: {issues_csv}")


if __name__ == "__main__":
    run_etl()