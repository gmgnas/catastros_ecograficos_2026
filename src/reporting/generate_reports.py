from __future__ import annotations

import base64
from datetime import datetime
import mimetypes
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from jinja2 import Environment, FileSystemLoader

from src.database.init_db import get_project_root
from src.reporting.report_data import get_general_report_payload, get_school_report_payload

# WeasyPrint desactivado: en Windows falla por librerías externas (GTK/Pango/Cairo).
# El script usa navegador headless (Edge/Chrome) o fpdf2 como fallback para PDF.
WEASYPRINT_AVAILABLE = False
_weasyprint = None

try:
    from fpdf import FPDF  # type: ignore

    FPDF_AVAILABLE = True
except Exception:
    FPDF_AVAILABLE = False


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(text).strip())
    return clean.strip("_") or "item"


def _latin1_safe(text: object) -> str:
    return str(text).encode("latin-1", "replace").decode("latin-1")


def _log_report(log_path: Path, message: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"[{ts}] {message}\n")


def _file_to_data_uri(file_path: Path) -> str:
    """Convierte una imagen local a data URI base64 para garantizar su renderizado en HTML y PDF."""
    if not file_path.exists():
        return ""
    mime, _ = mimetypes.guess_type(str(file_path))
    mime_type = mime or "image/jpeg"
    encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _find_browser_for_pdf() -> Path | None:
    """Busca Edge o Chrome para imprimir el HTML a PDF manteniendo el CSS y layout."""
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path.exists():
            return path

    for cmd in ("msedge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(cmd)
        if found:
            return Path(found)
    return None


def _render_html_to_pdf_browser(browser_exe: Path, html_path: Path, pdf_path: Path) -> None:
    cmd = [
        str(browser_exe),
        "--headless",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--virtual-time-budget=2000",
        f"--print-to-pdf={pdf_path.resolve()}",
        html_path.resolve().as_uri(),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _write_fallback_pdf_general(pdf_path: Path, payload: dict) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    alcance = f"Ano {payload['anio']}" if payload.get("anio") else "Historico Multianual"
    pdf.cell(0, 10, _latin1_safe(f"Resumen Catastro Ecografico {payload.get('anio', 2026)} - {alcance}"), ln=True)

    pdf.set_font("Helvetica", "", 10)
    k = payload.get("kpis", {})
    lines = [
        f"Generado: {payload.get('generado_en', '')}",
        f"Escuelas con catastro: {k.get('escuelas_participantes', 0)} | Localidades: {k.get('localidades_alcanzadas', 0)}",
        f"Relevados (Matricula): {k.get('total_alumnos_relevados', 0)}",
        f"Ecografias realizadas: {k.get('total_ecografias_realizadas', 0)}",
        f"Negativos: {k.get('negativos', 0)} | Positivos: {k.get('positivos', 0)} | Sospechosos: {k.get('sospechosos', 0)}",
        f"Ausentes: {k.get('ausentes', 0)} | No autorizados: {k.get('no_autorizados', 0)} | No quiso: {k.get('no_quiso', 0)}",
    ]
    for line in lines:
        pdf.cell(0, 6, _latin1_safe(line), ln=True)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "Detalle por Escuela", ln=True)
    pdf.set_font("Helvetica", "", 9)
    for e in payload.get("escuelas", []):
        row_txt = (
            f"{e.get('nombre_localidad', '')} - {e.get('nombre_escuela', '')} (N {e.get('numero_escuela', '')}): "
            f"Mat={e.get('matricula_total', 0)} | Eco={e.get('ecografias_realizadas', 0)} | "
            f"Neg={e.get('negativos', 0)} | Pos={e.get('positivos', 0)} | Aus={e.get('ausentes', 0)}"
        )
        pdf.cell(0, 5, _latin1_safe(row_txt), ln=True)

    pdf.output(str(pdf_path))


def _write_fallback_pdf_school(pdf_path: Path, payload: dict) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    meta = payload.get("metadata", {})
    k = payload.get("kpis", {})

    pdf.set_font("Helvetica", "B", 13)
    title = f"Informe Escolar - {meta.get('nombre_escuela', '')} (N {meta.get('numero_escuela', '')})"
    pdf.cell(0, 9, _latin1_safe(title), ln=True)

    pdf.set_font("Helvetica", "", 10)
    lines = [
        f"Localidad: {meta.get('localidad', '')} | Fecha relevamiento: {meta.get('fecha_relevamiento', '')}",
        f"Relevados (Matricula): {k.get('relevados_matricula', 0)} | Ecografias realizadas: {k.get('ecografias_realizadas', 0)}",
        f"Negativos: {k.get('negativos', 0)} | Positivos: {k.get('positivos', 0)} | Sospechosos: {k.get('sospechosos', 0)}",
        f"Ausentes: {k.get('ausentes', 0)} | No autorizados: {k.get('no_autorizados', 0)} | No quiso: {k.get('no_quiso', 0)}",
    ]
    for line in lines:
        pdf.cell(0, 6, _latin1_safe(line), ln=True)

    pdf.output(str(pdf_path))


def _export_pdf_from_html(
    html_path: Path,
    pdf_path: Path,
    html_str: str,
    root: Path,
    browser_exe: Path | None,
    fallback_fn,
    fallback_payload: dict,
    log_file: Path,
    label: str,
) -> Path | None:
    if WEASYPRINT_AVAILABLE and _weasyprint is not None:
        try:
            _weasyprint.HTML(string=html_str, base_url=str(root)).write_pdf(str(pdf_path))
            _log_report(log_file, f"Generado PDF {label} (WeasyPrint): {pdf_path.name}")
            return pdf_path
        except Exception as exc:
            _log_report(log_file, f"Error WeasyPrint en {label}: {exc}")

    if browser_exe is not None:
        try:
            _render_html_to_pdf_browser(browser_exe, html_path, pdf_path)
            _log_report(log_file, f"Generado PDF {label} ({browser_exe.name}): {pdf_path.name}")
            return pdf_path
        except Exception as exc:
            _log_report(log_file, f"Error navegador headless en {label}: {exc}")

    if FPDF_AVAILABLE:
        try:
            fallback_fn(pdf_path, fallback_payload)
            _log_report(log_file, f"Generado PDF {label} (fallback fpdf2): {pdf_path.name}")
            return pdf_path
        except Exception as exc:
            _log_report(log_file, f"Error generando PDF {label} con fpdf2: {exc}")

    return None


def generate_all_reports(db_path: Path | None = None, anio: int | None = 2026) -> dict:
    root = get_project_root()
    target_db = db_path or (root / "db" / "catastros.db")
    templates_dir = root / "templates"
    css_file = templates_dir / "css" / "reporte.css"
    log_file = root / "logs" / "reportes.log"

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    env = Environment(loader=FileSystemLoader(str(templates_dir)), autoescape=True)

    html_esc_dir = root / "reports" / "html" / "escuelas"
    html_gen_dir = root / "reports" / "html" / "general"
    pdf_esc_dir = root / "reports" / "pdf" / "escuelas"
    pdf_gen_dir = root / "reports" / "pdf" / "general"
    docs_dir = root / "docs"
    for d in (html_esc_dir, html_gen_dir, pdf_esc_dir, pdf_gen_dir, docs_dir):
        d.mkdir(parents=True, exist_ok=True)

    assets_dir = templates_dir / "assets"
    logo_izq_uri = _file_to_data_uri(assets_dir / "MIO.jpg")
    logo_der_uri = _file_to_data_uri(assets_dir / "ZOO.jpg")

    browser_exe = _find_browser_for_pdf()
    motor_pdf = (
        "weasyprint"
        if WEASYPRINT_AVAILABLE
        else (f"browser:{browser_exe.name}" if browser_exe else ("fpdf2" if FPDF_AVAILABLE else "ninguno"))
    )

    if not WEASYPRINT_AVAILABLE and browser_exe is None:
        _log_report(
            log_file,
            "WeasyPrint y navegador headless no detectados; "
            f"usando fallback fpdf2={'activo' if FPDF_AVAILABLE else 'no instalado'}.",
        )

    gen_payload = get_general_report_payload(target_db, anio=anio)
    gen_tpl = env.get_template("informe_general/reporte_general.html")
    gen_html = gen_tpl.render(
        **gen_payload,
        css_path=css_file.as_uri(),
        logo_izq_uri=logo_izq_uri,
        logo_der_uri=logo_der_uri,
    )

    scope_tag = f"anio_{anio}" if anio else "historico"
    gen_html_path = html_gen_dir / f"informe_general_{scope_tag}_{stamp}.html"
    gen_html_path.write_text(gen_html, encoding="utf-8")
    _log_report(log_file, f"Generado HTML general: {gen_html_path.name}")

    # Copiar el informe general a docs/index.html para GitHub Pages
    docs_index_path = docs_dir / "index.html"
    shutil.copyfile(gen_html_path, docs_index_path)
    _log_report(log_file, f"Copiado informe general a {docs_index_path.relative_to(root)}")

    gen_pdf_target = pdf_gen_dir / f"informe_general_{scope_tag}_{stamp}.pdf"
    gen_pdf_path = _export_pdf_from_html(
        html_path=gen_html_path,
        pdf_path=gen_pdf_target,
        html_str=gen_html,
        root=root,
        browser_exe=browser_exe,
        fallback_fn=_write_fallback_pdf_general,
        fallback_payload=gen_payload,
        log_file=log_file,
        label="general",
    )

    with sqlite3.connect(target_db) as conn:
        if anio is not None:
            rel_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id_relevamiento FROM relevamientos WHERE anio_relevamiento = ? ORDER BY id_relevamiento",
                    (anio,),
                )
            ]
        else:
            rel_ids = [
                r[0]
                for r in conn.execute("SELECT id_relevamiento FROM relevamientos ORDER BY id_relevamiento")
            ]

    esc_tpl = env.get_template("informe_escuela/reporte_escuela.html")
    school_html_count = 0
    school_pdf_count = 0

    for rel_id in rel_ids:
        payload = get_school_report_payload(target_db, rel_id)
        meta = payload["metadata"]
        slug = _slugify(f"{meta['anio_relevamiento']}_esc_{meta['numero_escuela']}_{meta['nombre_escuela']}")
        esc_html = esc_tpl.render(
            **payload,
            css_path=css_file.as_uri(),
            logo_izq_uri=logo_izq_uri,
            logo_der_uri=logo_der_uri,
        )

        out_html = html_esc_dir / f"{slug}_{stamp}.html"
        out_html.write_text(esc_html, encoding="utf-8")
        school_html_count += 1
        _log_report(log_file, f"Generado HTML escuela: {out_html.name}")

        out_pdf = pdf_esc_dir / f"{slug}_{stamp}.pdf"
        exported = _export_pdf_from_html(
            html_path=out_html,
            pdf_path=out_pdf,
            html_str=esc_html,
            root=root,
            browser_exe=browser_exe,
            fallback_fn=_write_fallback_pdf_school,
            fallback_payload=payload,
            log_file=log_file,
            label=f"escuela:{slug}",
        )
        if exported is not None:
            school_pdf_count += 1

    return {
        "motor_pdf": motor_pdf,
        "weasyprint_disponible": WEASYPRINT_AVAILABLE,
        "fpdf2_disponible": FPDF_AVAILABLE,
        "general_html": str(gen_html_path),
        "general_pdf": str(gen_pdf_path) if gen_pdf_path else None,
        "docs_index_html": str(docs_index_path),
        "informes_escuela_html": school_html_count,
        "informes_escuela_pdf": school_pdf_count,
        "log_path": str(log_file),
    }


if __name__ == "__main__":
    res = generate_all_reports(anio=2026)
    print("Resumen de generación de informes:", res)