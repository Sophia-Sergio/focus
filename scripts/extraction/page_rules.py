"""Page-level rules for the survey extractor.

Two sources:
  1. The consent sheet ("ASENTIMIENTO INFORMADO") is never survey data. When a PDF carries it, it is found by OCR
     of the top of pages 2-4 and removed before the pages are sent to the model.
  2. The reviewers' error codes (2026-09/error_codes.csv, from the sheet "Errores base de datos_Trabün"),
     keyed by file name. They say how to treat a file that differs from the standard form.

page_plan(pdf) returns everything the extractor needs to know about a PDF's pages.
"""
import csv
import functools
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional

import pdf2image

REPO = Path(__file__).resolve().parents[2]
ERROR_CODES_CSV = REPO / "2026-09" / "error_codes.csv"

ERROR_LABELS = {
    "1": "misma forma, faltan páginas",
    "2": "misma forma, sobran páginas de respuesta",
    "3a": "se duplica la portada, considerar página 1",
    "3b": "se duplica la portada, considerar página 2",
    "3a-3b": "se duplica la portada; usar la que lleva el folio indicado",
    "4a": "encuesta de 50 preguntas, aplicada con una de 68 forma control A",
    "4b": "encuesta de 50 preguntas, aplicada con una de 68 forma control B",
    "4c": "encuesta de 50 preguntas, aplicada con una de 68 forma trat A",
    "4d": "encuesta de 50 preguntas, aplicada con una de 68 forma trat B",
    "5a": "encuesta de 68 preguntas, aplicada con una de 50 forma control A",
    "5b": "encuesta de 68 preguntas, aplicada con una de 50 forma control B",
    "5c": "encuesta de 68 preguntas, aplicada con una de 50 forma trat A",
    "5d": "encuesta de 68 preguntas, aplicada con una de 50 forma trat B",
    "6": "se debe digitar a mano",
    "7": "no hay error",
    "9": "encuesta se descarta",
}
# Codes whose files are not extracted (a person keys them in, or they are discarded).
SKIP_CODES = {"6", "9"}
# Letter of the 4x/5x codes -> (group printed on the cover, form type). CTR = control group, TRT = treatment group.
FORM_BY_LETTER = {"a": ("CTR", "TEST-A"), "b": ("CTR", "TEST-B"), "c": ("TRT", "TEST-A"), "d": ("TRT", "TEST-B")}

OCR_PAGES = (2, 3, 4)          # the consent sheet comes after the cover(s), never first and never among the questions
_warned = {"ocr": False}


@functools.lru_cache(maxsize=1)
def load_error_codes(path: Optional[str] = None) -> Dict[str, Dict]:
    """file stem -> row of error_codes.csv (empty dict if the file is missing)."""
    p = Path(path) if path else ERROR_CODES_CSV
    if not p.exists():
        return {}
    with open(p, encoding="utf-8", newline="") as f:
        return {Path(r["archivo"]).stem: r for r in csv.DictReader(f)}


def skip_reason(pdf_path) -> Optional[str]:
    """Why this file must not be extracted (error code 6 or 9), else None. Reads only the CSV (no OCR)."""
    row = load_error_codes().get(Path(pdf_path).stem) or {}
    code = (row.get("codigo") or "").strip().lower()
    return f"código {code}: {ERROR_LABELS[code]}" if code in SKIP_CODES else None


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]+", " ", t)


def is_consent_text(ocr_text: str) -> bool:
    t = re.sub(r"\s+", " ", _norm(ocr_text))
    return "asentimiento" in t or "consentimiento informado" in t or ("informado" in t and "mayores de" in t)


def _ocr_top(image) -> str:
    w, h = image.size
    top = image.crop((0, 0, w, int(h * 0.3))).convert("L")
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        top.save(f.name)
        return subprocess.run(["tesseract", f.name, "-", "--psm", "6"], capture_output=True, text=True,
                              timeout=60).stdout


def detect_consent_pages(pdf_path, n_pages: int) -> List[int]:
    """1-based numbers of the consent pages (OCR of the top of pages 2-4). [] if none or OCR is unavailable."""
    pages = [p for p in OCR_PAGES if p <= n_pages]
    if not pages:
        return []
    if not shutil.which("tesseract"):
        if not _warned["ocr"]:
            print("  ⚠️  tesseract not found: consent pages are not removed locally (the prompt still tells the "
                  "model to ignore them). Install it with: brew install tesseract")
            _warned["ocr"] = True
        return []
    found = []
    for p in pages:
        try:
            im = pdf2image.convert_from_path(str(pdf_path), dpi=100, first_page=p, last_page=p)[0]
            if is_consent_text(_ocr_top(im)):
                found.append(p)
        except Exception:
            continue
    return found


def missing_ranges(text: str) -> List[range]:
    """Question ranges the reviewers say are absent ('Preguntas 16 a 25 son las que faltan', 'faltan preguntas 1 a 31')."""
    out = []
    for m in re.finditer(r"[Pp]reguntas (\d+) a (?:la )?(\d+)", text or ""):
        if re.search(r"falt", text[max(0, m.start() - 30):m.end() + 30], re.I):
            out.append(range(int(m.group(1)), int(m.group(2)) + 1))
    return out


@functools.lru_cache(maxsize=4096)
def page_plan(pdf_path) -> Dict:
    """What to do with the pages of one PDF.

    drop            {page number: reason} pages that are NOT sent to the model
    keep            page numbers that are sent, in order
    code, label     the reviewers' error code for this file ('' if the file is not in the sheet) and its meaning
    note            the reviewers' comment + observation, verbatim
    form_questions  50 / 68 when the code fixes which form was applied or expected, else None (use the page count)
    form_hint       (group, type) the code letter implies for 4x/5x codes, else None
    skip            reason the file must not be extracted (codes 6 and 9), else None
    missing         question ranges the reviewers say are absent (code 1)
    """
    path = Path(pdf_path)
    try:
        n = pdf2image.pdfinfo_from_path(str(path))["Pages"]
    except Exception:
        n = None
    row = load_error_codes().get(path.stem) or {}
    code = (row.get("codigo") or "").strip().lower()
    note = " — ".join(x for x in (row.get("comentario"), row.get("observacion_focus")) if x)
    drop: Dict[int, str] = {}
    if n:
        for p in detect_consent_pages(path, n):
            drop[p] = "hoja de consentimiento (asentimiento informado)"
        if code == "3a" and 2 <= n:
            drop.setdefault(2, "portada duplicada (código 3a: se usa la página 1)")
        elif code == "3b" and 1 <= n:
            drop.setdefault(1, "portada duplicada (código 3b: se usa la página 2)")
    keep = [p for p in range(1, (n or 0) + 1) if p not in drop]

    form_questions = None
    form_hint = None
    if code and code[0] in "45" and len(code) == 2:
        form_questions = 68 if code[0] == "4" else 50     # the form actually applied (the other one was expected)
        form_hint = FORM_BY_LETTER.get(code[1])
    elif code in {"1", "2", "3a", "3b", "3a-3b"} and (row.get("preguntas_esperadas") or "").isdigit():
        form_questions = int(row["preguntas_esperadas"])  # same form as expected
    return {"n_pages": n, "drop": drop, "keep": keep, "code": code, "label": ERROR_LABELS.get(code, ""),
            "note": note, "form_questions": form_questions, "form_hint": form_hint,
            "skip": (f"código {code}: {ERROR_LABELS[code]}" if code in SKIP_CODES else None),
            "missing": missing_ranges(note) if code == "1" else []}
