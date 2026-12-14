#!/usr/bin/env python3
"""Write the digitalizadas count into column S of the 'Planilla revisión encuestas' sheet.

Usage:
  sheets_write_digitalizadas.py            # dry run: auth, verify alignment, print summary
  sheets_write_digitalizadas.py --write    # actually write S2:S<n>
  sheets_write_digitalizadas.py --write --overwrite   # also replace non-empty S cells

Source of counts: 2026-09/conteo_digitalizadas_05_12.csv (keyed by RBD/curso/letra).
Safety: rows are matched by (RBD, Curso, Letra) read live from the sheet, never by position,
and S1 must equal the expected header. Only column S is touched.
Needs GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_DESKTOP in scripts/.env.
First run opens a browser for consent (scope: spreadsheets).
"""
import csv, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "download"))
from drive_auth import get_credentials  # noqa: E402
from googleapiclient.discovery import build  # noqa: E402

SHEET_ID = "12RAlJIxO0WfhVasOsnla9z-T5sUpdmkdz9utQoktBjw"
TAB = "Hoja 1"
HEADER_S = "digitalizadas_27_11"
COUNTS = Path(__file__).resolve().parents[1] / "2026-09" / "conteo_digitalizadas_05_12.csv"
TOKEN = Path.home() / ".credentials" / "sheets_writer.json"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def main():
    write = "--write" in sys.argv
    overwrite = "--overwrite" in sys.argv
    counts = {}
    for r in csv.DictReader(open(COUNTS, encoding="utf-8")):
        counts[(r["RBD"].strip(), r["Curso"].strip(), r["Letra"].strip().upper())] = int(r["S_digitalizadas_27_11"])

    creds = get_credentials(scopes=SCOPES, token_path=TOKEN)
    api = build("sheets", "v4", credentials=creds).spreadsheets().values()
    rng = f"'{TAB}'!A1:S"
    rows = api.get(spreadsheetId=SHEET_ID, range=rng).execute().get("values", [])
    hdr = rows[0] if rows else []
    if len(hdr) < 19 or hdr[18].strip() != HEADER_S:
        sys.exit(f"S1 is {hdr[18] if len(hdr) > 18 else None!r}, expected {HEADER_S!r}; aborting")

    out, missing, nonempty = [], [], 0
    for i, r in enumerate(rows[1:], start=2):
        r = r + [""] * (19 - len(r))
        key = (r[1].strip(), r[7].strip(), r[8].strip().upper())
        if not key[0]:
            out.append([r[18]]); continue  # keep blank/unrelated rows untouched
        if key not in counts:
            missing.append((i, key)); out.append([r[18]]); continue
        if str(r[18]).strip() and not overwrite:
            nonempty += 1; out.append([r[18]]); continue
        out.append([counts[key]])

    matched = len(out) - len(missing)
    print(f"sheet rows: {len(rows)-1}, keys in counts: {len(counts)}, "
          f"no count for row: {len(missing)}, S already filled (kept): {nonempty}")
    if missing: print("  rows without a count (left as-is):", missing[:10])
    print("  total to be written:", sum(v[0] for v in out if isinstance(v[0], int)))
    if not write:
        print("DRY RUN - nothing written. Re-run with --write.")
        return
    api.update(spreadsheetId=SHEET_ID, range=f"'{TAB}'!S2:S{len(out)+1}",
               valueInputOption="RAW", body={"values": out}).execute()
    print(f"wrote S2:S{len(out)+1}")


if __name__ == "__main__":
    main()
