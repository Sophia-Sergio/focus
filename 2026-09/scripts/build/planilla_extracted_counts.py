#!/usr/bin/env python3
"""Count survey PDFs per colegio/curso/letra and write them into column O
("digitalizadas") of the 'Planilla revisión encuestas_entrega 1 y 2' Google Sheet.

Usage:
    python3 2026-09/scripts/build/planilla_extracted_counts.py [--pdf-dir DIR] [--dry-run]
                                                            [--file-id ID] [--sheet NAME]

The sheet is updated IN PLACE through the Sheets API, touching only column O of rows
whose (RBD, Curso, Letra) key is known. Header, other columns and other tabs are left
alone. Cells in column O that already hold text (manual notes) are NOT overwritten and
are listed at the end. Rows with a key but no PDFs get 0.

A survey PDF such as 46654A1.pdf encodes RBD=4665, curso=4, letra=A, survey #1
(RBD + curso digit + letra + number); after rename_by_folio.py the name is the folio.
Rosters/reports (Nomina, Reporte, Lista...) are ignored.

Auth: full Drive scope token (~/.credentials/drive_uploader_full.json, created by
scripts/download/itservicios/upload_pdfs_to_drive.py). Prints PDF groups whose key is
not in the sheet.
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "download"))
sys.path.insert(0, str(REPO / "scripts" / "extraction"))

from googleapiclient.discovery import build
from drive_auth import get_credentials
from extract_all_surveys import is_survey_pdf

FILE_ID = "12RAlJIxO0WfhVasOsnla9z-T5sUpdmkdz9utQoktBjw"
SHEET_NAME = "Hoja 1"
SCOPES = ["https://www.googleapis.com/auth/drive"]
TOKEN = Path.home() / ".credentials" / "drive_uploader_full.json"
SURVEY_RE = re.compile(r"^(\d+)(\d)([A-Z])(\d+)$")  # RBD, curso, letra, n
COL_RBD, COL_CURSO, COL_LETRA, COL_OUT = 1, 7, 8, 14  # 0-based: B, H, I, O
DEFAULT_PDF_DIR = REPO / "2026-09" / "pdfs"


def count_pdfs(pdf_dir: Path) -> Counter:
    counts = Counter()
    for f in pdf_dir.rglob("*.pdf"):
        if not is_survey_pdf(f):
            continue
        m = SURVEY_RE.match(f.stem)
        if m:
            rbd, curso, letra, _ = m.groups()
            counts[(int(rbd), int(curso), letra)] += 1
    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR)
    ap.add_argument("--file-id", default=FILE_ID)
    ap.add_argument("--sheet", default=SHEET_NAME, help="Tab name (default: %(default)s)")
    ap.add_argument("--dry-run", action="store_true", help="Show what would be written, change nothing")
    args = ap.parse_args()

    counts = count_pdfs(args.pdf_dir)
    print(f"Counted {sum(counts.values())} survey PDFs in {len(counts)} rbd/curso/letra groups")

    svc = build("sheets", "v4", credentials=get_credentials(scopes=SCOPES, token_path=TOKEN))
    rows = svc.spreadsheets().values().get(
        spreadsheetId=args.file_id, range=f"'{args.sheet}'!A1:O",
        valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])

    def cell(row, i):
        return row[i] if i < len(row) else None

    data, seen, total, kept = [], set(), 0, []
    for r, row in enumerate(rows[1:], start=2):
        rbd, curso, letra = cell(row, COL_RBD), cell(row, COL_CURSO), cell(row, COL_LETRA)
        if rbd in (None, "") or curso in (None, "") or not letra:
            continue
        key = (int(rbd), int(curso), str(letra).strip().upper())
        seen.add(key)
        current = cell(row, COL_OUT)
        if isinstance(current, str) and current.strip():
            kept.append((r, key, current))   # manual note: leave it alone
            continue
        n = counts.get(key, 0)
        total += n
        data.append({"range": f"'{args.sheet}'!O{r}", "values": [[n]]})

    unmatched = {k: v for k, v in counts.items() if k not in seen}
    print(f"{len(data)} rows to write in column O (total {total} PDFs matched)")
    if kept:
        print(f"Skipped {len(kept)} rows whose column O already has a note:")
        for r, key, note in kept:
            print(f"  row {r} {key}: {note[:60]!r} (PDFs: {counts.get(key, 0)})")
    if unmatched:
        print(f"WARNING: {sum(unmatched.values())} PDFs in {len(unmatched)} groups not in the sheet:")
        for k, v in sorted(unmatched.items()):
            print(f"  RBD {k[0]} curso {k[1]} letra {k[2]}: {v}")

    if args.dry_run:
        print("Dry run: nothing written.")
        return
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=args.file_id,
        body={"valueInputOption": "RAW", "data": data}).execute()
    print(f"Updated https://docs.google.com/spreadsheets/d/{args.file_id}/edit")


if __name__ == "__main__":
    main()
