from pathlib import Path
import os
import subprocess
import sys


def main() -> None:
    root = Path(__file__).resolve().parent
    xlsx_path = root / "data" / "input" / "CATASTROS ECOG. 2026.xlsx"
    if not xlsx_path.exists():
        raise FileNotFoundError(f"No se encontró el archivo: {xlsx_path}")

    python_exe = root / ".venv" / "Scripts" / "python.exe"
    py = str(python_exe) if python_exe.exists() else sys.executable

    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)

    print(f"Cargando Excel en SQLite desde: {xlsx_path.relative_to(root)}")
    subprocess.run([py, str(root / "main.py")], cwd=root, env=env, check=True)

    print("Regenerando reportes...")
    subprocess.run([py, str(root / "generar.py")], cwd=root, env=env, check=True)


if __name__ == "__main__":
    main()