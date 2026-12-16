from __future__ import annotations
from datetime import datetime, date
import re
import unicodedata
import pandas as pd


CANONICAL_COLUMNS = {
    "n°": "nro_registro",
    "n": "nro_registro",
    "nro": "nro_registro",
    "numero": "nro_registro",
    "nombre y apellido": "nombre_apellido",
    "apellido y nombre": "nombre_apellido",
    "alumno": "nombre_apellido",
    "nombre": "nombre_apellido",
    "dni": "dni",
    "documento": "dni",
    "fecha de nacimiento": "fecha_nacimiento",
    "fecha nacimiento": "fecha_nacimiento",
    "f. nacimiento": "fecha_nacimiento",
    "f nac": "fecha_nacimiento",
    "sexo": "sexo",
    "genero": "sexo",
    "grado": "grado",
    "curso": "grado",
    "resultado": "resultado",
    "otra patologia": "otra_patologia",
    "patologia": "otra_patologia",
    "patologias": "otra_patologia",
    "observaciones": "observaciones",
    "observacion": "observaciones",
    "fecha": "fecha_registro",
    "fecha relevamiento": "fecha_registro",
    "escuela": "escuela_fila",
}

VALID_RESULTS = {
    "NEGATIVO": "NEGATIVO",
    "NEG": "NEGATIVO",
    "POSITIVO": "POSITIVO",
    "POS": "POSITIVO",
    "SOSPECHOSO": "SOSPECHOSO",
    "SOSP": "SOSPECHOSO",
    "AUSENTE": "AUSENTE",
    "AUS": "AUSENTE",
    "NO AUTORIZADO": "NO AUTORIZADO",
    "NO AUTORIZADA": "NO AUTORIZADO",
    "SIN AUTORIZACION": "NO AUTORIZADO",
    "NO QUISO": "NO QUISO",
    "SE NEGO": "NO QUISO",
}

NON_STUDENT_CATEGORY_RULES = [
    ("Familiar", ("familiar", "flia", "madre", "padre", "mama", "papa", "hermano", "hermana", "abuelo", "abuela", "tio", "tia", "hijo", "hija")),
    ("Docente / Personal", ("docente", "maestro", "maestra", "profesor", "profesora", "directivo", "portero", "portera", "auxiliar", "personal", "empleado")),
    ("Adulto", ("adulto", "adulta", "mayor", "acompanante", "vecino", "vecina")),
    ("Control", ("control", "seguimiento", "recontrol")),
]


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalize_key(text: str) -> str:
    cleaned = strip_accents(str(text)).lower().strip()
    cleaned = re.sub(r"[^a-z0-9\s°.]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_date(value) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")

    raw = str(value).strip()
    if not raw or raw.lower() in {"nan", "none", "nat", "-", "s/d", "sd"}:
        return None

    if re.fullmatch(r"\d{5}(\.0+)?", raw):
        try:
            dt = pd.to_datetime(float(raw), unit="D", origin="1899-12-30")
            return dt.strftime("%Y-%m-%d")
        except Exception:
            return None

    parsed = pd.to_datetime(raw, dayfirst=True, errors="coerce")
    if pd.isna(parsed):
        return None
    if parsed.year < 1900 or parsed.year > 2100:
        return None
    return parsed.strftime("%Y-%m-%d")


def normalize_dni(value) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    raw = str(value).strip()
    if raw.endswith(".0"):
        raw = raw[:-2]
    digits = re.sub(r"\D", "", raw)
    return digits if digits else None


def normalize_sexo(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "NO_ESPECIFICADO"
    s = strip_accents(str(value)).upper().strip()
    if s in {"M", "MASC", "MASCULINO", "VARON", "H"}:
        return "M"
    if s in {"F", "FEM", "FEMENINO", "MUJER"}:
        return "F"
    if s in {"X", "NO BINARIO", "NB"}:
        return "X"
    return "NO_ESPECIFICADO"


def normalize_result(value) -> tuple[str, str | None]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "NO_RECONOCIDO", None
    raw = str(value).strip()
    if not raw:
        return "NO_RECONOCIDO", None
    key = strip_accents(raw).upper().strip()
    key = re.sub(r"\s+", " ", key)
    return VALID_RESULTS.get(key, "NO_RECONOCIDO"), raw


def parse_matricula(value) -> int | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    digits = re.findall(r"\d+", str(value))
    return int(digits[0]) if digits else None


def split_pathologies(value) -> list[str]:
    """Conserva la denominación original de patologías (soporta múltiples separadas por ';' o '/')."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    raw = str(value).strip()
    if not raw or raw.lower() in {"-", "ninguna", "no", "sin datos", "s/d", "nan", "none"}:
        return []
    parts = [p.strip() for p in re.split(r"[;|/]+", raw) if p.strip()]
    return parts


def classify_school_student(
    grado: str | None,
    observaciones: str | None,
    nombre: str | None,
) -> tuple[int, str | None, str | None]:
    """
    Devuelve (es_alumno_escolar, categoria_no_alumno, motivo_no_alumno).
    Prioridad:
      1. Si el GRADO indica rol no escolar -> no alumno.
      2. Si hay grado escolar válido -> alumno (aunque observaciones mencione 'madre', 'control', etc.).
      3. Si no hay grado -> revisar observaciones y nombre para clasificar no escolar.
    """
    grado_clean = strip_accents(str(grado or "")).lower().strip()
    obs_clean = strip_accents(str(observaciones or "")).lower().strip()
    nom_clean = strip_accents(str(nombre or "")).lower().strip()

    # 1. El grado/rol es la señal más fuerte
    for category, keywords in NON_STUDENT_CATEGORY_RULES:
        for kw in keywords:
            if kw in grado_clean:
                return 0, category, f"Grado/rol indica '{grado}'"

    # 2. Si hay grado escolar válido, es alumno
    if grado_clean:
        return 1, None, None

    # 3. Sin grado: revisar observaciones y nombre
    for category, keywords in NON_STUDENT_CATEGORY_RULES:
        for kw in keywords:
            if kw in obs_clean:
                return 0, category, f"Observación indica '{observaciones}'"
            if kw in nom_clean:
                return 0, category, f"Detalle en nombre indica '{nombre}'"

    return 0, "Otro / Sin grado informado", "Sin grado escolar informado"


def transform_sheet_block(sheet_block: dict, default_year: int = 2026) -> dict:
    """Transforma y normaliza la metadata y los registros de una hoja."""
    meta = sheet_block["metadata"]
    fecha_rel = normalize_date(meta.get("fecha_relevamiento_raw"))
    anio_rel = int(fecha_rel[:4]) if fecha_rel else default_year
    fecha_rel_final = fecha_rel or f"{anio_rel}-01-01"

    cleaned_meta = {
        "localidad": (meta.get("localidad") or "SIN_LOCALIDAD").strip().upper(),
        "numero_escuela": str(meta.get("numero_escuela") or sheet_block["hoja_origen"]).strip(),
        "nombre_escuela": str(meta.get("nombre_escuela") or sheet_block["hoja_origen"]).strip(),
        "fecha_relevamiento": fecha_rel_final,
        "fecha_relevamiento_inferida": fecha_rel is None,
        "anio_relevamiento": anio_rel,
        "periodo_relevamiento": str(anio_rel),
        "matricula_total": parse_matricula(meta.get("matricula_raw")),
        "hoja_origen": sheet_block["hoja_origen"],
    }

    cleaned_rows = []
    for raw_row in sheet_block["rows"]:
        mapped = {
            "nro_registro": None,
            "nombre_apellido": None,
            "dni": None,
            "fecha_nacimiento": None,
            "sexo": "NO_ESPECIFICADO",
            "grado": None,
            "resultado": "NO_RECONOCIDO",
            "resultado_original": None,
            "patologias_originales": [],
            "observaciones": None,
            "fecha_registro": None,
            "escuela_fila": None,
            "es_alumno_escolar": 1,
            "categoria_no_alumno": None,
            "motivo_no_alumno": None,
            "_fila_excel": raw_row.get("_fila_excel"),
            "_fecha_nac_raw": None,
            "_fecha_reg_raw": None,
        }

        for col_name, val in raw_row.items():
            if col_name == "_fila_excel":
                continue
            canon = CANONICAL_COLUMNS.get(normalize_key(col_name))
            if not canon:
                continue

            if canon == "nro_registro" and val is not None:
                mapped["nro_registro"] = str(val).strip()
            elif canon == "nombre_apellido" and val is not None:
                mapped["nombre_apellido"] = re.sub(r"\s+", " ", str(val).strip())
            elif canon == "dni":
                mapped["dni"] = normalize_dni(val)
            elif canon == "fecha_nacimiento":
                mapped["_fecha_nac_raw"] = val
                mapped["fecha_nacimiento"] = normalize_date(val)
            elif canon == "sexo":
                mapped["sexo"] = normalize_sexo(val)
            elif canon == "grado" and val is not None:
                g_str = str(val).strip()
                if g_str.lower() not in {"-", "s/d", "sd", "nan", "none", ""}:
                    mapped["grado"] = g_str
            elif canon == "resultado":
                std_res, orig_res = normalize_result(val)
                mapped["resultado"] = std_res
                mapped["resultado_original"] = orig_res
            elif canon == "otra_patologia":
                mapped["patologias_originales"] = split_pathologies(val)
            elif canon == "observaciones" and val is not None:
                obs_str = str(val).strip()
                if obs_str.lower() not in {"nan", "none", ""}:
                    mapped["observaciones"] = obs_str
            elif canon == "fecha_registro":
                mapped["_fecha_reg_raw"] = val
                mapped["fecha_registro"] = normalize_date(val)
            elif canon == "escuela_fila" and val is not None:
                mapped["escuela_fila"] = str(val).strip()

        es_alumno, cat_no_alumno, motivo = classify_school_student(
            mapped["grado"], mapped["observaciones"], mapped["nombre_apellido"]
        )
        mapped["es_alumno_escolar"] = es_alumno
        mapped["categoria_no_alumno"] = cat_no_alumno
        mapped["motivo_no_alumno"] = motivo

        cleaned_rows.append(mapped)

    return {
        "metadata": cleaned_meta,
        "rows": cleaned_rows,
        "filas_sin_dni": sheet_block.get("filas_sin_dni", 0),
        "error_estructura": sheet_block.get("error_estructura"),
    }