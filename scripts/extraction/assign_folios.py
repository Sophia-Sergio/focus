#!/usr/bin/env python3
"""Assign a new folio to the surveys of a curso folder that have none (metadata.folio is null).

Folio = prefix + correlative, e.g. 47626D1. The prefix (rbd + curso-2026 minus 1 + letra) comes from the PDF names in the folder
and is checked against the roster 2026-09/Nomina_estudiantes_C1yC2.xlsx (columns rbd, Curso 2026, letra). The correlative
starts at 1 and skips the numbers the roster or the folder's printed folios already use for that prefix, so a new folio never repeats a roster folio.
Surveys are numbered in file order (folio number of the PDF name). The new folio replaces the null metadata.folio and metadata.folio_asignado is set to true as the mark; PDFs are not touched.
Folios already printed in the folder's JSONs (and earlier assignments) are never reused.

  python3 scripts/extraction/assign_folios.py "2026-09/pdfs/BIOBÍO/Liceo La Asunción/6D" [more folders] [--dry-run] [--force]
Run it when a curso has finished extracting. Re-running keeps existing assignments unless --force (renumbers the marked ones).
"""
import argparse, json, re, sys, unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROSTER = REPO / "2026-09" / "Nomina_estudiantes_C1yC2.xlsx"
PREFIX = re.compile(r"^(\d+[A-Z])(\d+)$")


def roster_folios():
    import openpyxl
    wb = openpyxl.load_workbook(ROSTER, read_only=True)
    used = {}
    for r in list(wb["Nómina pre digitacion"].iter_rows(values_only=True))[1:]:
        m = PREFIX.match(r[0]) if isinstance(r[0], str) else None
        if m:
            used.setdefault(m.group(1), set()).add(int(m.group(2)))
    return used


def num(p):
    return int(PREFIX.match(p.stem).group(2))


def process(folder, used, dry, force):
    jsons = sorted((p for p in folder.glob("*.json") if PREFIX.match(p.stem)), key=num)
    if not jsons:
        print(f"{folder}: no survey JSONs"); return
    prefixes = {PREFIX.match(p.stem).group(1) for p in jsons}
    if len(prefixes) != 1:
        print(f"{folder}: several prefixes {sorted(prefixes)}, skipped"); return
    prefix = prefixes.pop()
    taken = set(used.get(prefix, ()))
    if not taken:
        print(f"WARNING {folder.name}: prefix {prefix} not in the roster; numbering from 1")
    todo, kept = [], 0
    for p in jsons:
        data = json.loads(p.read_text(encoding="utf-8"))
        meta = data["metadata"]
        if meta.get("folio_asignado") is True and force:       # renumber: drop the earlier assignment
            meta["folio"], meta["folio_asignado"] = None, None
        elif isinstance(meta.get("folio_asignado"), str):      # old format (folio kept null, new folio in folio_asignado)
            meta["folio"], meta["folio_asignado"] = None, None
        if meta.get("folio"):
            m = PREFIX.match(str(meta["folio"]))
            if m and m.group(1) == prefix:
                taken.add(int(m.group(2)))                      # printed (or already assigned) folios are never reused
            kept += meta.get("folio_asignado") is True
            continue
        todo.append((p, data))
    n = 0
    print(f"{folder.name}: prefix {prefix}, taken {len(taken)} (roster + printed folios); {len(todo)} to assign, {kept} already assigned")
    for p, data in todo:
        n += 1
        while n in taken:
            n += 1
        taken.add(n)
        folio = f"{prefix}{n}"
        print(f"  {p.stem} -> {folio}")
        if dry:
            continue
        raw = p.read_text(encoding="utf-8")
        data["metadata"]["folio"] = folio
        data["metadata"]["folio_asignado"] = True
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + ("\n" if raw.endswith("\n") else ""), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="renumber even if folio_asignado exists")
    a = ap.parse_args()
    used = roster_folios()
    for f in a.folders:
        process(f.resolve(), used, a.dry_run, a.force)


if __name__ == "__main__":
    main()
