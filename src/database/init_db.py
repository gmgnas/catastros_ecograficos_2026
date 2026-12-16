from pathlib import Path
import sqlite3


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def init_database(db_path: Path | None = None, schema_path: Path | None = None) -> Path:
    root = get_project_root()
    target_db = db_path or (root / "db" / "catastros.db")
    target_schema = schema_path or (root / "src" / "database" / "schema.sql")

    target_db.parent.mkdir(parents=True, exist_ok=True)
    if not target_schema.exists():
        raise FileNotFoundError(f"No se encontró el esquema SQL: {target_schema}")

    sql_script = target_schema.read_text(encoding="utf-8")
    with sqlite3.connect(target_db) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(sql_script)
        conn.commit()

    return target_db


if __name__ == "__main__":
    db_file = init_database()
    print(f"Base de datos creada/verificada en: {db_file}")