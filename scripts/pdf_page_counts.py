#!/usr/bin/env python3
"""Count pages of every survey PDF and flag the ones that differ from their form type.

Usage:
  pdf_page_counts.py                 # writes 2026-09/pdf_page_counts.csv and pdf_page_outliers.json
  pdf_page_counts.py --sheet         # also uploads the CSV as a Google Sheet (Drive token)

Only files whose name starts with a digit (the folio) count; Lista-de-curso, Nomina-de-estudiantes,
Reporte-por-curso and similar are ignored.
Layout read: pdfs/<REGION>/<COLEGIO>/<CURSO><LETRA>/<archivo>.pdf  (e.g. .../4A/46654A1.pdf)
Expected pages = most common page count (>1) inside each colegio+curso+letra folder, since every
folder holds a single form. Form type: 5 pages -> 50 questions (4°-5° or 5°-6°); 6 pages -> 68 questions (6°-7° or 7°-8°).
Status: OK / MENOS (fewer pages than expected) / MAS (more pages than expected).
"""
import csv, json, re, sys, collections
from pathlib import Path
from pypdf import PdfReader

BASE = Path(__file__).resolve().parents[1] / "2026-09"
PDFS = BASE / "pdfs"
OUT_CSV = BASE / "pdf_page_counts.csv"
OUT_JSON = BASE / "pdf_page_outliers.json"
HEAD = ["Región", "Colegio", "Curso", "Letra", "Archivo", "Páginas", "Tipo", "Páginas esperadas", "Estado"]


def form_type(expected, curso):
    # The printed header (4°-5°, 5°-6°, 6°-7°, 7°-8°) sets the grade range, not the curso folder, so only the
    # structure is reported: 5 pages = 50 questions, 6 pages = 68 questions.
    if expected == 5: return "50 preg."
    if expected == 6: return "68 preg."
    return f"{expected}p?"


def main():
    rows = []
    for p in sorted(PDFS.rglob("*.pdf")):
        rel = p.relative_to(PDFS).parts
        if not p.name[0].isdigit(): continue  # survey scans are named by folio (46654A1.pdf); skip Lista/Nomina/Reporte/etc.
        try: n = len(PdfReader(str(p)).pages)
        except Exception: n = 0
        if len(rel) == 4 and (m := re.fullmatch(r"(\d)([A-Z])", rel[2])):
            rows.append([rel[0], rel[1], m[1], m[2], rel[3], n])
        else:  # loose file outside a curso folder
            rows.append([rel[0], rel[1] if len(rel) > 2 else "", "", "", "/".join(rel[1:]), n])
    groups = collections.defaultdict(collections.Counter)
    for r in rows:
        if r[2] and r[5] > 1: groups[tuple(r[:4])][r[5]] += 1
    out = []
    for r in rows:
        g = groups.get(tuple(r[:4]))
        exp = g.most_common(1)[0][0] if g else ""
        status = "SIN CURSO" if not r[2] else ("OK" if r[5] == exp else ("MENOS" if r[5] < exp else "MAS"))
        out.append(r + [form_type(exp, r[2]) if exp else "", exp, status])
    with open(OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([HEAD] + out)
    odd = [dict(zip(HEAD, r)) for r in out if r[8] != "OK"]
    OUT_JSON.write_text(json.dumps({"total": len(out), "rows": odd}, ensure_ascii=False, indent=1))
    c = collections.Counter(r[8] for r in out)
    print(f"{len(out)} PDFs -> {OUT_CSV.name}; {dict(c)}")
    if "--sheet" in sys.argv: make_sheet(out)


def make_sheet(out):
    """Upload the CSV to Drive converting it to a Google Sheet (reuses the Drive-scope token)."""
    sys.path.insert(0, str(Path(__file__).parent / "download"))
    from drive_auth import get_credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from google.auth.exceptions import RefreshError
    tok = Path.home() / ".credentials" / "drive_uploader_full.json"
    try:
        creds = get_credentials(scopes=["https://www.googleapis.com/auth/drive"], token_path=tok)
    except RefreshError:  # expired/revoked token: drop it and go through the browser consent again
        tok.unlink()
        creds = get_credentials(scopes=["https://www.googleapis.com/auth/drive"], token_path=tok)
    drive = build("drive", "v3", credentials=creds)
    f = drive.files().create(
        body={"name": "Páginas por PDF - encuestas 2026-09", "mimeType": "application/vnd.google-apps.spreadsheet"},
        media_body=MediaFileUpload(str(OUT_CSV), mimetype="text/csv"), fields="id,webViewLink").execute()
    print(f["webViewLink"])


if __name__ == "__main__":
    main()
