from pathlib import Path
import sqlite3
import pandas as pd


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def main() -> None:
    root = Path(__file__).resolve().parent
    db_path = root / "db" / "catastros.db"
    xlsx_path = root / "data" / "input" / "CATASTROS ECOG. 2026.xlsx"

    if not xlsx_path.exists():
        print(f"[AVISO] No se encontró el archivo Excel en: {xlsx_path}")
        return

    with sqlite3.connect(db_path) as conn:
        pat_cols = _columns(conn, "patologias")
        rc_cols = _columns(conn, "registros_catastro")
        p_expr = (
            "COALESCE(p.denominacion_original, '') || ' ' || COALESCE(p.nombre_patologia, '')"
            if "nombre_patologia" in pat_cols
            else "COALESCE(p.denominacion_original, '')"
        )
        col_esc = "rc.es_alumno_escolar" if "es_alumno_escolar" in rc_cols else "1 AS es_alumno_escolar"
        col_dup = "rc.es_duplicado" if "es_duplicado" in rc_cols else "0 AS es_duplicado"

        rows_reg = conn.execute(
            f"""
            SELECT
                rp.id_registro_patologia,
                rp.id_registro,
                p.denominacion_original,
                rc.id_relevamiento,
                {col_esc},
                {col_dup}
            FROM registro_patologias rp
            INNER JOIN patologias p ON rp.id_patologia = p.id_patologia
            INNER JOIN registros_catastro rc ON rp.id_registro = rc.id_registro
            WHERE UPPER({p_expr}) LIKE '%ECHINOCOCCUS%'
            """
        ).fetchall()
        print(f"=== DB registro_patologias (ECHINOCOCCUS): {len(rows_reg)} ===")
        for r in rows_reg:
            print(r)

    print("\n=== EXCEL data/input/CATASTROS ECOG. 2026.xlsx ===")
    xl = pd.ExcelFile(xlsx_path)
    total_xlsx = 0
    for hoja in xl.sheet_names:
        df = xl.parse(hoja, dtype=str).fillna("")
        mask = df.apply(
            lambda col: col.str.contains("ECHINOCOCCUS", case=False, na=False)
        ).any(axis=1)
        cnt = int(mask.sum())
        total_xlsx += cnt
        if cnt > 0:
            print(f"--- Hoja '{hoja}': {cnt} fila(s) ---")
            print(df[mask].to_string())
    print(f"Total filas con ECHINOCOCCUS en el Excel: {total_xlsx}")


if __name__ == "__main__":
    main()