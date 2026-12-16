from pathlib import Path
from reporting.generate_reports1 import generate_all_reports

res = generate_all_reports(db_path=Path("db/catastros.db"), anio=2026)
print(res)