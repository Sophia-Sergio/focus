#!/usr/bin/env python3
"""
2026-09: survey JSONs -> CSVs for the Stata pipeline (2026-09/bd/do).

    python3 2026-09/scripts/build/json_to_csv.py 2026-09/pdfs \
        --out 2026-09/bd/csv --nomina 2026-09/Nomina_estudiantes_C1yC2.xlsx

Outputs (in --out):
  bd_<4_5|5_6|6_7|7_8>_<A|B>.csv   one per header range and form; p1..pN in the PRINTED order.
  bd_50_consolidada.csv            4-5 and 5-6 (50 items), A and B, p1..p50 in form-A order.
  bd_68_consolidada.csv            6-7 and 7-8 (68 items), A and B, p1..p68 in form-A order.
  equivalencias.csv                common item <-> position in A <-> position in B.
  excluidas.csv                    JSONs left out and why.
  nomina.csv                       (with --nomina) the roster with snake_case headers.

Answer cells are "1".."4", or a letter for a missing answer:
  a = blank, b = double mark, c = sheet missing, d = no equivalent on the printed form.
Stata turns the letters into the extended missing values .a .b .c .d (recode_missing.do).

Left out: variants with a suffix (46654A2_5c_50.json), dot-files, reviewers' codes 6 and 9
(discarded) and, unless --include-projection, JSONs with metadata.projection.
"""

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

SURVEY_STEM = re.compile(r"^(\d+[A-Z]\d+|\d{5,})$")
GRADES = ["4_5", "5_6", "6_7", "7_8"]
GRADE_CODE = {g: i + 1 for i, g in enumerate(GRADES)}
N_ITEMS = {"4_5": 50, "5_6": 50, "6_7": 68, "7_8": 68}
CERTAINTY_ITEMS = {50: 31, 68: 49}          # form A: items 1..cert are certainty, the rest frequency
DISCARD_CODES = {"6", "9"}
GROUP_CODE = {"CTR": 1, "TRT": 2}

ID_COLUMNS = [
    "folio", "folio_fuente", "folio_impreso", "folio_dup", "grado_form", "grupo", "tipo_orig",
    "nombre", "rut", "edad", "sexo", "fecha", "colegio", "carpeta_curso",
    "error_code", "revisar", "manuscrito", "n_blank", "n_double",
]


def pos_in_b(k: int, n: int) -> int:
    """Position in form B of the item that is number k in form A."""
    cert = CERTAINTY_ITEMS[n]
    return k + 19 if k <= cert else k - cert


def equivalences():
    rows = []
    for n in (50, 68):
        cert = CERTAINTY_ITEMS[n]
        for k in range(1, n + 1):
            rows.append({"n_items": n, "pregunta_comun": k, "pos_A": k, "pos_B": pos_in_b(k, n),
                         "escala": "certeza" if k <= cert else "frecuencia"})
    return rows


def grade_of(meta):
    raw = meta.get("form_grade_range") or meta.get("grade_range") or ""
    m = re.search(r"(\d)\D+(\d)", raw)
    g = f"{m.group(1)}_{m.group(2)}" if m else None
    return g if g in GRADE_CODE else None


def form_of(meta):
    t = (meta.get("type") or "").strip().upper()
    return t[-1] if t[-1:] in ("A", "B") else None


def cell(resp):
    ans = resp.get("answer")
    if ans in (1, 2, 3, 4):
        return str(ans)
    note = (resp.get("notes") or "").lower()
    if "múltiples" in note or "multiples" in note or len(resp.get("marked_columns") or []) > 1:
        return "b"
    if "hoja faltante" in note:
        return "c"
    if "sin equivalente" in note:
        return "d"
    return "a"


def load_surveys(root: Path, include_projection: bool):
    surveys, excluded = [], []
    for jp in sorted(root.rglob("*.json")):
        if jp.name.startswith(".") or "_" in jp.stem or not SURVEY_STEM.match(jp.stem):
            continue
        try:
            d = json.loads(jp.read_text(encoding="utf-8"))
        except Exception as e:
            excluded.append((jp, f"JSON ilegible: {e}"))
            continue
        if not isinstance(d, dict) or "metadata" not in d or "responses" not in d:
            continue
        m = d["metadata"]
        if m.get("error_code") in DISCARD_CODES:
            excluded.append((jp, f"código {m['error_code']}: se descarta"))
            continue
        if "projection" in m and not include_projection:
            excluded.append((jp, "projection (caso especial)"))
            continue
        grade, form = grade_of(m), form_of(m)
        if not grade or not form:
            excluded.append((jp, f"sin grado o tipo (grado={m.get('grade_range')!r}, tipo={m.get('type')!r})"))
            continue
        surveys.append((jp, d, grade, form))
    return surveys, excluded


def folio_of(jp, m):
    return m.get("final_folio") or m.get("folio") or m.get("survey_id") or jp.stem


def build_row(jp, d, grade, form, dup_count):
    m, n = d["metadata"], N_ITEMS[grade]
    answers = {}
    for r in d["responses"]:
        try:
            answers[int(r.get("question"))] = cell(r)
        except (TypeError, ValueError):
            continue
    cells = [answers.get(i, "a") for i in range(1, n + 1)]
    folio = folio_of(jp, m)
    row = {
        "folio": folio,
        "folio_fuente": m.get("folio_source") or "",
        "folio_impreso": "" if m.get("folio_printed") is None else int(bool(m.get("folio_printed"))),
        "folio_dup": int(dup_count[folio] > 1),
        "grado_form": GRADE_CODE[grade],
        "grupo": GROUP_CODE.get((m.get("form_group") or "").upper(), ""),
        "tipo_orig": 1 if form == "A" else 2,
        "nombre": m.get("student_name") or "",
        "rut": m.get("student_run") or "",
        "edad": "" if m.get("student_age") is None else m.get("student_age"),
        "sexo": "" if m.get("student_gender") is None else m.get("student_gender"),
        "fecha": m.get("date") or "",
        "colegio": m.get("school_name") or "",
        "carpeta_curso": m.get("grade_folder") or "",
        "error_code": m.get("error_code") or "",
        "revisar": "; ".join(m.get("revisar") or []),
        "manuscrito": "; ".join(m.get("handwritten_fields") or []),
        "n_blank": cells.count("a"),
        "n_double": cells.count("b"),
    }
    return row, cells


def reorder_to_form_a(cells, n):
    """cells = printed order of form B; returns the items in form-A order."""
    return [cells[pos_in_b(k, n) - 1] for k in range(1, n + 1)]


def write_csv(path: Path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_nomina(xlsx: Path, out: Path):
    import openpyxl
    ws = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)["Nómina pre digitacion"]
    names = ["folio", "tipo_2026", "rbd", "nom_est", "region", "curso_2026", "curso_agrupado", "letra",
             "sexo_nom", "modelo", "grupo_nom", "cohorte", "nombre_completo", "rut_num", "rut_dv"]
    rows = []
    for i, r in enumerate(ws.iter_rows(values_only=True)):
        if i == 0 or r[0] is None:
            continue
        vals = list(r[:15])
        for j in (0, 2, 5, 11, 13):                 # folio, rbd, curso, cohorte, rut_num: 621364.0 -> 621364
            if isinstance(vals[j], float) and vals[j].is_integer():
                vals[j] = int(vals[j])
        rows.append(["" if v is None else v for v in vals])
    write_csv(out, names, rows)
    return len(rows)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", help="folder with the survey JSONs, e.g. 2026-09/pdfs")
    ap.add_argument("--out", default="2026-09/bd/csv")
    ap.add_argument("--nomina", help="roster xlsx; writes nomina.csv")
    ap.add_argument("--include-projection", action="store_true")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    surveys, excluded = load_surveys(Path(args.root), args.include_projection)

    folios = Counter(folio_of(jp, d["metadata"]) for jp, d, _, _ in surveys)

    per_form = {(g, f): [] for g in GRADES for f in "AB"}
    cons = {50: [], 68: []}
    for jp, d, grade, form in surveys:
        row, cells = build_row(jp, d, grade, form, folios)
        n = N_ITEMS[grade]
        per_form[(grade, form)].append(list(row.values()) + cells)
        common = cells if form == "A" else reorder_to_form_a(cells, n)
        cons[n].append(list(row.values()) + common)

    for (g, f), rows in per_form.items():
        write_csv(out / f"bd_{g}_{f}.csv", ID_COLUMNS + [f"p{i}" for i in range(1, N_ITEMS[g] + 1)], rows)
    for n, rows in cons.items():
        write_csv(out / f"bd_{n}_consolidada.csv", ID_COLUMNS + [f"p{i}" for i in range(1, n + 1)], rows)
    eq = equivalences()
    write_csv(out / "equivalencias.csv", list(eq[0]), [list(r.values()) for r in eq])
    write_csv(out / "excluidas.csv", ["json", "motivo"], [[str(p), why] for p, why in excluded])

    print(f"Encuestas incluidas: {len(surveys)}  |  excluidas: {len(excluded)}")
    for (g, f), rows in per_form.items():
        print(f"  bd_{g}_{f}.csv: {len(rows)}")
    for n, rows in cons.items():
        print(f"  bd_{n}_consolidada.csv: {len(rows)}")
    dups = sorted(k for k, v in folios.items() if v > 1)
    if dups:
        print(f"  ATENCIÓN: {len(dups)} folios repetidos (columna folio_dup): {', '.join(dups[:10])}")
    if args.nomina:
        print(f"  nomina.csv: {write_nomina(Path(args.nomina), out / 'nomina.csv')} filas")
    print(f"Escrito en {out}")


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
