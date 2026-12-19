#!/usr/bin/env python3
"""
Survey PDF Extraction Script
Processes PDF survey files and extracts responses to JSON format.

Big jobs: a folder with more than 200 pending surveys automatically runs through the Batches API
(as if --batch --wait were given); pass --sync to force the synchronous API.

Usage examples:
    # Batches API (50% cheaper; results arrive asynchronously, usually < 1 hour)
    python3 extract_all_surveys.py /path/to/pdfs --batch --wait     # submit and wait
    python3 extract_all_surveys.py /path/to/pdfs --batch            # submit only
    python3 extract_all_surveys.py /path/to/pdfs --collect          # fetch finished results

    # Process all pending PDFs in the default directory (./digitalizadas)
    python3 extract_all_surveys.py

    # Process all pending PDFs in a specific directory
    python3 extract_all_surveys.py /path/to/digitalizadas

    # Process a single PDF file
    python3 extract_all_surveys.py /path/to/survey.pdf

    # Test run — process only 3 files
    python3 extract_all_surveys.py --test

    # Reprocess files that already have JSON output
    python3 extract_all_surveys.py --force

    # Limit to first N files
    python3 extract_all_surveys.py --max-files 10

    # Set delay between API requests (default: 1.0s)
    python3 extract_all_surveys.py --delay 2.0

    # Pass API key explicitly (overrides .env)
    python3 extract_all_surveys.py --api-key sk-ant-...

API key is loaded automatically from scripts/.env (ANTHROPIC_API_KEY=...).
"""

import os
import json
import sys
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import re
import time

# Try to import required libraries
try:
    import pypdf
except ImportError:
    print("Error: pypdf library not found. Installing...")
    os.system("pip3 install pypdf")
    import pypdf

try:
    from PIL import Image
    import pdf2image
except ImportError:
    print("Error: Pillow and pdf2image not found. Installing...")
    os.system("pip3 install Pillow pdf2image")
    from PIL import Image
    import pdf2image

try:
    import anthropic
except ImportError:
    print("Error: anthropic library not found. Installing...")
    os.system("pip3 install anthropic")
    import anthropic

try:
    from dotenv import load_dotenv
except ImportError:
    os.system("pip3 install python-dotenv")
    from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).parent))
from page_rules import page_plan, skip_reason   # consent-page removal + the reviewers' error codes

# Load .env from scripts/ directory (one level up from this file)
load_dotenv(Path(__file__).parent.parent / ".env")


MODEL_ID = "claude-haiku-5-5"
# Second look: questions the first pass flagged as "Múltiples respuestas detectadas" are re-read by this model.
# Haiku 5.5 does not apply the erased-mark / small-residual-mark rules reliably; Sonnet 5.5 does.
RECHECK_MODEL = "claude-sonnet-5-5"

# USD per million tokens, standard (synchronous) API. Batch API = 50% off all of these. Prompt-cache writes cost
# 1.25x input (5-min TTL) or 2x (1-hour TTL); cache reads cost 0.1x input. Thinking tokens are billed as output.
# Update when models or prices change (Haiku 5.5 prices are for prompts up to 100K tokens).
MODEL_PRICING = {
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write_5m": 2.50, "cache_write_1h": 4.00, "cache_read": 0.10},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write_5m": 0.125, "cache_write_1h": 0.20, "cache_read": 0.01},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00, "cache_write_5m": 1.25, "cache_write_1h": 2.00, "cache_read": 0.10},
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00, "cache_write_5m": 3.75, "cache_write_1h": 6.00, "cache_read": 0.30},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00, "cache_write_5m": 2.50, "cache_write_1h": 4.00, "cache_read": 0.20},
    "claude-sonnet-4-5-20250929": {"input": 3.00, "output": 15.00, "cache_write_5m": 3.75, "cache_write_1h": 6.00, "cache_read": 0.30},
}
ACTIVE_MODEL = MODEL_ID          # set from --model
BATCH_DISCOUNT = 0.5


def build_usage(usage, model: Optional[str] = None, batch: bool = False) -> Dict:
    """Turn an Anthropic `usage` object into a token/cost summary (batch pricing if batch=True)."""
    model = model or ACTIVE_MODEL
    price = MODEL_PRICING.get(model) or MODEL_PRICING[MODEL_ID]    # unknown model: cost is only an estimate
    input_tokens = getattr(usage, "input_tokens", 0) or 0
    output_tokens = getattr(usage, "output_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cc = getattr(usage, "cache_creation", None)
    w5 = getattr(cc, "ephemeral_5m_input_tokens", None) if cc else None
    w1 = getattr(cc, "ephemeral_1h_input_tokens", None) if cc else None
    if w5 is None and w1 is None:          # no TTL breakdown: assume the 5-minute rate
        w5, w1 = cache_write, 0
    cost = (
        input_tokens * price["input"]
        + output_tokens * price["output"]
        + (w5 or 0) * price["cache_write_5m"]
        + (w1 or 0) * price["cache_write_1h"]
        + cache_read * price["cache_read"]
    ) / 1_000_000
    if batch:
        cost *= BATCH_DISCOUNT
    return {
        "model": model,
        "batch": batch,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_creation_input_tokens": cache_write,
        "cache_read_input_tokens": cache_read,
        "total_tokens": input_tokens + output_tokens + cache_write + cache_read,
        "cost_usd": round(cost, 6),
    }


def validate_rut(rut: str) -> bool:
    """Validate a Chilean RUT using the official modulo-11 algorithm."""
    if not rut:
        return False
    clean = rut.replace(".", "").replace("-", "").upper().strip()
    if len(clean) < 2:
        return False
    body, dv = clean[:-1], clean[-1]
    if not body.isdigit():
        return False
    suma = 0
    multiplo = 2
    for digit in reversed(body):
        suma += int(digit) * multiplo
        multiplo = multiplo + 1 if multiplo < 7 else 2
    remainder = suma % 11
    result = 11 - remainder
    expected = "0" if result == 11 else ("K" if result == 10 else str(result))
    return dv == expected


# The form variant is set by the printed header ("ESTUDIANTES 4° - 5°", "5° - 6°", "6° - 7°", "7° - 8°"), NOT by the
# school folder: Liceo La Asunción's 5th and 6th grades use the 5° - 6° form, other schools' use 4° - 5° / 6° - 7°.
# Layout by PDF length: 5 pages = 50 questions (4° - 5°, 5° - 6°); 6+ pages = 68 questions (6° - 7°, 7° - 8°; some
# sheets carry a second cover / consent / repeated pages). Both A and B exist for each grade range.
FORM_VARIANTS = {50: ["4° - 5°", "5° - 6°"], 68: ["6° - 7°", "7° - 8°"]}


def form_layout(pdf_path) -> Dict:
    """total_questions, scale_1_end, the possible grade ranges and a fallback range.
    Order of authority: the reviewers' error code (which form was applied / expected), then the number of pages
    that are actually sent (consent sheet and duplicated cover removed), then the folder's grade."""
    plan = page_plan(str(pdf_path))
    pages = len(plan["keep"]) if plan["n_pages"] else None
    m = re.match(r"^(\d)([A-Z])$", Path(pdf_path).parent.name)
    grade = int(m.group(1)) if m else None
    if plan["form_questions"]:
        wide = plan["form_questions"] == 68
    elif pages is not None:
        wide = pages >= 6
    else:                                   # unreadable PDF: fall back to the folder's grade
        wide = grade is not None and grade >= 6
    total = 68 if wide else 50
    default = ({6: "6° - 7°", 7: "6° - 7°", 8: "7° - 8°"}.get(grade) or "6° - 7°") if wide else \
              ("5° - 6°" if grade == 6 else "4° - 5°")
    return {"total_questions": total, "scale_1_end": 49 if wide else 31, "options": FORM_VARIANTS[total],
            "default_range": default, "pages": pages, "plan": plan}


class SurveyExtractor:
    """Extracts survey data from PDF files using Claude API."""

    # Reasoning effort: None = the model default ("high" on Sonnet 5.5); or "low" | "medium" | "high" | "xhigh" | "max".
    # Lower effort = fewer thinking tokens = cheaper/faster. Set from --effort.
    effort: Optional[str] = None

    def __init__(self, api_key: Optional[str] = None):
        """Initialize the extractor with Anthropic API key."""
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY not found. "
                "Set it as an environment variable or pass it to the constructor."
            )
        # Explicit timeout: the SDK default waits up to 10 minutes on a stalled request.
        self.client = anthropic.Anthropic(api_key=self.api_key, timeout=300.0, max_retries=2)

    def pdf_to_base64_images(self, pdf_path: str, keep: Optional[List[int]] = None) -> List[Dict]:
        """Convert PDF pages to content blocks: a "Scan page N" label then the base64 image, for the pages in
        `keep` (1-based; None = all). Dropped pages (consent sheet, duplicated cover) are never sent."""
        try:
            # Convert PDF to images
            images = pdf2image.convert_from_path(pdf_path, dpi=200)

            image_data = []
            for i, image in enumerate(images):
                if keep is not None and (i + 1) not in keep:
                    continue
                image_data.append({"type": "text", "text": f"Scan page {i + 1}"})
                # Convert to RGB if necessary
                if image.mode != 'RGB':
                    image = image.convert('RGB')

                # Save to bytes
                import io
                import base64
                buffer = io.BytesIO()
                image.save(buffer, format='PNG')
                img_bytes = buffer.getvalue()
                img_base64 = base64.b64encode(img_bytes).decode('utf-8')

                image_data.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": img_base64
                    }
                })

            return image_data
        except Exception as e:
            print(f"Error converting PDF to images: {e}")
            return []

    def prepare_request(self, pdf_path: str, cache_ttl: Optional[str] = None) -> Optional[Tuple[Dict, Dict]]:
        """Build the Messages API params for one PDF -> (params, ctx), or None if unreadable.

        The (identical for every survey) extraction rules go in a cached system block placed before
        the images; only the page images and the small task context vary per survey.
        cache_ttl: None/"5m" (default) or "1h" (recommended for batches).
        """
        lay = form_layout(pdf_path)
        plan = lay["plan"]
        images = self.pdf_to_base64_images(pdf_path, plan["keep"] if plan["n_pages"] else None)
        if not images:
            print(f"Failed to convert PDF to images: {pdf_path}")
            return None

        filename_without_ext = Path(pdf_path).stem

        grade_range, total_questions, scale_1_end = lay["default_range"], lay["total_questions"], lay["scale_1_end"]
        options = " or ".join(f'"{r}"' for r in lay["options"])

        rules_path = Path(__file__).parent.parent.parent / ".claude" / "extraction_rules.md"
        extraction_rules = rules_path.read_text(encoding="utf-8")

        # NOTE: the survey_id/filename is deliberately NOT given to the model (Python injects it). When it was,
        # the model copied it into `folio` for scans that have no folio printed.
        context = f"""## Task Context
- form_grade_range: read it from the header band of page 1; for this PDF it is {options}
- total_questions: {total_questions}
- The order of the two scales depends on the form type printed at the top of page 1:
  - TEST-A: Scale 1 (Certainty) applies to questions 1–{scale_1_end}, then Scale 2 (Frequency) to questions {scale_1_end + 1}–{total_questions}
  - TEST-B: Scale 2 (Frequency) applies to questions 1–19, then Scale 1 (Certainty) to questions 20–{total_questions}
  - Column titles: Scale 1 (Certainty) = No es cierto / Poco cierto / Bastante cierto / Muy cierto; Scale 2 (Frequency) = Nunca / Rara vez / A veces / Siempre. They are identical in every grade range
  - Always confirm with the header band of the table that contains each question
- extraction_date: "{datetime.now().strftime('%Y-%m-%d')}"
{self.pages_context(plan)}
The extraction rules are in the system prompt. Extract the survey shown in the images above."""

        cache_control = {"type": "ephemeral"}
        if cache_ttl and cache_ttl != "5m":
            cache_control["ttl"] = cache_ttl
        params = {
            "model": ACTIVE_MODEL,
            # Sonnet 5.5 thinks by default (adaptive) and rejects non-default `temperature`; thinking tokens
            # count toward max_tokens, so leave room for them (a full survey answer is only ~1-2k tokens).
            "max_tokens": 16000,
            "system": [{"type": "text", "text": extraction_rules, "cache_control": cache_control}],
            "messages": [{"role": "user", "content": images + [{"type": "text", "text": context}]}],
        }
        if self.effort:
            params["output_config"] = {"effort": self.effort}
        ctx = {"pdf_path": str(pdf_path), "survey_id": filename_without_ext, "grade_range": grade_range,
               "total_questions": total_questions, "options": lay["options"], "plan": plan}
        return params, ctx

    @staticmethod
    def pages_context(plan: Dict) -> str:
        """Task-context lines about which scanned pages were sent and what the reviewers' code says (may be '')."""
        if not plan.get("n_pages"):
            return ""
        lines = [f"- Scanned pages: the PDF has {plan['n_pages']}; sent below: {', '.join(map(str, plan['keep']))}. "
                 f"Each image is preceded by its label \"Scan page N\". The first page sent is the cover (\"page 1\" in the rules)"]
        for pg, why in sorted(plan["drop"].items()):
            lines.append(f"- Scan page {pg} was removed before sending ({why})")
        code = plan["code"]
        if code and code != "7":
            lines.append(f"- Reviewers' error code for this file: {code} = {plan['label']}")
        if plan["note"]:
            lines.append(f"- Reviewers' note (human, may be informal): {plan['note']}")
        if code == "3a-3b":
            lines.append("- Two covers are sent: take the metadata from the cover whose printed folio equals the folio "
                         "in the reviewers' note; if neither matches, from the first one")
        if plan["form_hint"]:
            grp, typ = plan["form_hint"]
            lines.append(f"- The code says the form actually applied is {typ}, group {'control (CTR)' if grp == 'CTR' else 'treatment (TRT)'}, "
                         f"and total_questions above is for that form. Still report what the header band prints")
        if plan["missing"]:
            rng = ", ".join(f"{r.start}–{r.stop - 1}" for r in plan["missing"])
            lines.append(f"- Questions {rng} are not in the scan (missing sheet): answer null for them")
        return "\n".join(lines) + "\n"

    @staticmethod
    def response_text(message) -> str:
        """Concatenate the text blocks (the response may begin with thinking blocks). Raises on a refusal or
        when the output was cut off by max_tokens, since the JSON would be unusable."""
        stop = getattr(message, "stop_reason", None)
        if stop == "refusal":
            raise RuntimeError(f"model refused the request ({getattr(message, 'stop_details', None)})")
        text = "".join(b.text for b in message.content if getattr(b, "type", None) == "text")
        if stop == "max_tokens":
            raise RuntimeError("response truncated at max_tokens; raise max_tokens")
        return text

    @staticmethod
    def context_for(pdf_path: str) -> Dict:
        """The per-survey context (same rules as prepare_request) without rendering images."""
        lay = form_layout(pdf_path)
        return {"pdf_path": str(pdf_path), "survey_id": Path(pdf_path).stem, "grade_range": lay["default_range"],
                "total_questions": lay["total_questions"], "options": lay["options"], "plan": lay["plan"]}

    SCALE_1 = ["No es cierto", "Poco cierto", "Bastante cierto", "Muy cierto"]
    SCALE_2 = ["Nunca", "Rara vez", "A veces", "Siempre"]

    @staticmethod
    def _norm_label(text) -> str:
        import unicodedata
        t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
        return re.sub(r"\s+", " ", t.lower()).strip()

    @staticmethod
    def enforce_mark_rule(responses: List[Dict], scale_1_end: Optional[int] = None) -> int:
        """Apply the mark-counting rule deterministically from the model's evidence:
          marked_columns = CLEAR marks, faint_columns = tiny traces (a speck, tiny tick, very light shading).
          exactly 1 clear mark          -> that is the answer (tiny traces elsewhere are noted, not counted)
          2+ clear marks                -> null (invalid, multiple answers)
          0 clear, exactly 1 faint      -> that column ("Respuesta borrosa pero visible")
          0 clear, 2+ faint             -> null (invalid)
          nothing                       -> null (no answer)
        Overrides the model's own `answer` when it disagrees. If `marked_labels` (header text of each clear
        column) contradicts the column number (in either scale) the answer is set to null with a review note.
        Responses without `marked_columns` are left untouched. Returns how many answers were overridden."""
        def clean(xs):
            return sorted({c for c in xs if isinstance(c, int) and 1 <= c <= 4}) if isinstance(xs, list) else []
        def listed(cols):
            return ", ".join(map(str, cols[:-1])) + f" y {cols[-1]}"

        changed = 0
        for r in responses:
            if not isinstance(r.get("marked_columns"), list):
                continue
            clear = clean(r["marked_columns"])
            faint = [c for c in clean(r.get("faint_columns")) if c not in clear]
            r["marked_columns"] = clear
            if "faint_columns" in r or faint:
                r["faint_columns"] = faint
            note_in = str(r.get("notes") or "")
            keep = "" if note_in.startswith(("Inválido", "Sin respuesta", "Revisar", "Marca tenue", "Respuesta borrosa")) else note_in
            if len(clear) == 1:
                new_answer = clear[0]
                new_note = (f"Marca tenue ignorada en columna {', '.join(map(str, faint))}" if faint else keep)
            elif len(clear) >= 2:
                new_answer = None
                new_note = f"Inválido: Múltiples respuestas detectadas - marca en columna {listed(clear)}"
            elif len(faint) == 1:
                new_answer, new_note = faint[0], "Respuesta borrosa pero visible"
            elif len(faint) >= 2:
                new_answer = None
                new_note = f"Inválido: Múltiples respuestas detectadas - marcas tenues en columna {listed(faint)}"
            else:
                new_answer, new_note = None, "Sin respuesta visible"
            labels = r.get("marked_labels")
            if isinstance(labels, list) and clear:
                # The scale order differs by form (TEST-A: certainty then frequency; TEST-B: frequency then
                # certainty), so accept the label of EITHER scale at that column position. A label that
                # belongs to a different position (e.g. "Bastante cierto" under column 2) is still caught.
                ok_labels = [{SurveyExtractor._norm_label(SurveyExtractor.SCALE_1[c - 1]),
                              SurveyExtractor._norm_label(SurveyExtractor.SCALE_2[c - 1])} for c in clear]
                given = [SurveyExtractor._norm_label(x) for x in labels]
                if len(given) != len(clear) or any(g not in ok for g, ok in zip(given, ok_labels)):
                    new_answer = None
                    new_note = (f"Revisar: la columna marcada ({', '.join(map(str, clear))}) no coincide con la "
                                f"etiqueta leída ({', '.join(map(str, labels)) or 'ninguna'})")
            if r.get("answer") != new_answer:
                changed += 1
            r["answer"], r["notes"] = new_answer, new_note
        return changed

    HANDWRITTEN_REASONS = {"student_run": "rut llenado a mano", "student_name": "nombre llenado a mano",
                           "student_gender": "sexo llenado a mano", "other": "anotación manuscrita fuera de los campos"}

    @staticmethod
    def add_review_flags(meta: Dict, responses: List[Dict]) -> None:
        """Set meta["revisar"] (list of reasons a person should look at this survey; [] = none) and
        meta["revisar_preguntas"] (questions with an unusual mark). Reasons, in this order:
        "marca encontrada" (a question with a tiny trace, multiple marks, a blurry-only mark or a label mismatch),
        "rut llenado a mano", "nombre llenado a mano", "sexo llenado a mano", "anotación manuscrita fuera de los campos".
        Handwritten reasons come from the model's `handwritten_fields` (ignored if it is absent)."""
        unusual = []
        for r in responses:
            note = str(r.get("notes") or "")
            if r.get("faint_columns") or note.startswith(("Inválido", "Respuesta borrosa", "Revisar", "Marca tenue")):
                unusual.append(str(r.get("question")))
        reasons = ["marca encontrada"] if unusual else []
        hw = meta.get("handwritten_fields")
        if isinstance(hw, list):
            meta["handwritten_fields"] = [f for f in SurveyExtractor.HANDWRITTEN_REASONS if f in hw]
            reasons += [SurveyExtractor.HANDWRITTEN_REASONS[f] for f in meta["handwritten_fields"]]
        meta["revisar"] = reasons
        meta["revisar_preguntas"] = unusual

    @staticmethod
    def build_survey_data(response_text: str, ctx: Dict, usage, batch: bool = False) -> Optional[Dict]:
        """Parse the model's JSON and inject everything Python already knows."""
        pdf_path = ctx["pdf_path"]
        filename_without_ext = ctx["survey_id"]
        json_match = re.search(r'\{[\s\S]*\}', response_text)
        if not json_match:
            print(f"No JSON found in response for {pdf_path}")
            print(f"Response: {response_text[:500]}")
            return None
        survey_data = json.loads(json_match.group(0))
        meta = survey_data.get("metadata", {})
        meta["survey_id"] = filename_without_ext
        read = meta.get("form_grade_range")
        meta["form_grade_range"] = read if read in ctx.get("options", []) else None   # model-read header, validated
        meta["grade_range"] = meta["form_grade_range"] or ctx["grade_range"]
        # Header band of page 1 (TRT = treatment group, CTR = control group) and the page/error-code context
        group = str(meta.get("form_group") or "").strip().upper()
        meta["form_group"] = group if group in ("TRT", "CTR") else None
        header = meta.get("form_header")
        meta["form_header"] = re.sub(r"\s+", " ", str(header)).strip() if header else None
        plan = ctx.get("plan") or {}
        meta["scan_pages"] = plan.get("n_pages")
        meta["pages_skipped"] = [{"page": pg, "reason": why} for pg, why in sorted((plan.get("drop") or {}).items())]
        meta["error_code"] = plan.get("code") or None
        meta["error_label"] = plan.get("label") or None
        meta["error_note"] = plan.get("note") or None
        meta["extraction_date"] = datetime.now().strftime("%Y-%m-%d")
        meta["total_questions"] = ctx["total_questions"]
        meta["school_name"] = Path(pdf_path).parent.parent.name
        meta["grade_folder"] = Path(pdf_path).parent.name
        # Folio check: the model only transcribes it; Python derives the flags
        folio = meta.get("folio")
        folio = re.sub(r"\s+", "", str(folio)).upper() if folio else None
        meta["folio"] = folio
        meta["folio_printed"] = folio is not None
        meta["folio_matches_survey_id"] = (folio == filename_without_ext.upper()) if folio else None
        # Inject valid_rut right after student_run
        if "student_run" in meta:
            new_meta = {}
            for k, v in meta.items():
                new_meta[k] = v
                if k == "student_run":
                    new_meta["valid_rut"] = validate_rut(str(v))
            survey_data["metadata"] = new_meta
        else:
            survey_data["metadata"] = meta
        scale_1_end = 49 if ctx["total_questions"] == 68 else 31
        survey_data["metadata"]["mark_rule_overrides"] = SurveyExtractor.enforce_mark_rule(
            survey_data.get("responses", []), scale_1_end)
        # Code 1: the reviewers say these questions are not in the scan -> no answer, whatever the model read
        gone = {q for rg in plan.get("missing") or [] for q in rg}
        for r in survey_data.get("responses", []):
            if str(r.get("question")).isdigit() and int(r["question"]) in gone:
                r.update({"answer": None, "marked_columns": [], "faint_columns": [], "marked_labels": [],
                          "notes": "Hoja faltante (código 1)"})
        SurveyExtractor.add_review_flags(survey_data["metadata"], survey_data.get("responses", []))
        if plan.get("code") and plan["code"] != "7":
            survey_data["metadata"]["revisar"].append(f"código de error {plan['code']}: {plan['label']}")
        survey_data["extraction_usage"] = build_usage(usage, batch=batch)
        return survey_data

    recheck_enabled = True

    @staticmethod
    def multiple_mark_questions(responses: List[Dict]) -> List[str]:
        """Questions invalid because of 2+ CLEAR marks (not tiny traces, not blank)."""
        return [str(r.get("question")) for r in responses
                if r.get("answer") is None and isinstance(r.get("marked_columns"), list)
                and len(r["marked_columns"]) >= 2
                and str(r.get("notes") or "").startswith("Inválido: Múltiples respuestas detectadas")]

    def recheck_params(self, pdf_path: str, qs: List[str]) -> Optional[Dict]:
        """Messages API params for the second look at ONLY questions `qs` with RECHECK_MODEL (the page images
        are sent again, the instruction asks for just those rows). cache_ttl 1h so a batch shares the rules."""
        prepared = self.prepare_request(pdf_path, cache_ttl="1h")
        if not prepared:
            return None
        params, _ctx = prepared
        params["model"] = RECHECK_MODEL
        task = (f"## Re-check task\nA first pass read questions {', '.join(qs)} as having several marks. "
                f"Look again ONLY at the rows with those question numbers and apply the rules in the system "
                f"prompt to each one, in particular the erased-looking mark and small residual mark rules. "
                f"Reply with ONLY this JSON, one object per requested question, and nothing else (no "
                f"metadata, no other questions):\n"
                f'{{"responses": [{{"question": "N", "answer": 1, "marked_columns": [1], "faint_columns": [], '
                f'"marked_labels": ["..."], "notes": ""}}]}}')
        params["messages"][0]["content"].append({"type": "text", "text": task})
        return params

    def apply_recheck(self, data: Dict, qs: List[str], message, batch: bool = False) -> None:
        """Merge the re-check reply into `data`: each returned row goes through enforce_mark_rule and replaces the
        first-pass row only if it now has an answer (then `recheck` = {model, before}); everything else is kept."""
        text = self.response_text(message)
        m = re.search(r'\{[\s\S]*\}', text)
        new_rows = {str(r.get("question")): r for r in json.loads(m.group(0)).get("responses", [])} if m else {}
        changed = []
        for row in data["responses"]:
            q = str(row.get("question"))
            new = new_rows.get(q)
            if q not in qs or not new:
                continue
            before = {"answer": row.get("answer"), "marked_columns": row.get("marked_columns")}
            cand = {k: new[k] for k in ("marked_columns", "faint_columns", "marked_labels", "notes", "answer")
                    if k in new}
            self.enforce_mark_rule([cand])
            if cand.get("answer") is not None:
                row.update(cand)
                row["recheck"] = {"model": RECHECK_MODEL, "before": before}
                changed.append(q)
        u = build_usage(message.usage, model=RECHECK_MODEL, batch=batch)
        data["recheck_usage"] = u
        data["metadata"]["recheck"] = {"questions": qs, "resolved": changed, "model": RECHECK_MODEL}
        self.add_review_flags(data["metadata"], data["responses"])
        print(f"  ↻ recheck {RECHECK_MODEL}: {len(qs)} question(s) re-read, {len(changed)} resolved "
              f"({', '.join(changed) or 'none'}), ${u['cost_usd']:.4f}")

    def recheck_multiple(self, data: Dict, pdf_path: str) -> Dict:
        """Synchronous second look (single files and --sync runs) at ONLY the questions flagged
        "Múltiples respuestas detectadas". Batch runs use submit_recheck_batches instead (50% cheaper).
        Failures keep the first-pass result."""
        if not self.recheck_enabled or not data:
            return data
        qs = self.multiple_mark_questions(data.get("responses", []))
        if not qs:
            return data
        try:
            params = self.recheck_params(pdf_path, qs)
            if not params:
                return data
            call = dict(params)
            if "output_config" in call:
                call["extra_body"] = {"output_config": call.pop("output_config")}
            self.apply_recheck(data, qs, self.client.messages.create(**call))
        except Exception as e:                      # never lose the first-pass extraction over a failed recheck
            print(f"  ⚠ recheck failed ({e}); keeping first-pass answers")
        return data

    def extract_survey_data(self, pdf_path: str, max_retries: int = 3) -> Optional[Dict]:
        """Extract survey data from a PDF file (synchronous API) with retry logic."""
        try:
            print(f"Processing: {pdf_path}")
            prepared = self.prepare_request(pdf_path)
            if not prepared:
                return None
            params, ctx = prepared
            print(f"  Folder: {Path(pdf_path).parent.name} → {ctx['total_questions']} questions")

            for attempt in range(max_retries):
                try:
                    call_params = dict(params)
                    if "output_config" in call_params:   # older SDKs (<0.76) don't know this parameter
                        call_params["extra_body"] = {"output_config": call_params.pop("output_config")}
                    message = self.client.messages.create(**call_params)
                    data = self.build_survey_data(self.response_text(message), ctx, message.usage)
                    return self.recheck_multiple(data, pdf_path)
                except anthropic.RateLimitError:
                    wait_time = (2 ** attempt) * 5  # Exponential backoff: 5s, 10s, 20s
                    print(f"⚠️  Rate limit hit. Waiting {wait_time}s before retry {attempt + 1}/{max_retries}...")
                    time.sleep(wait_time)
                    if attempt == max_retries - 1:
                        print(f"❌ Rate limit exceeded after {max_retries} attempts")
                        raise
                except anthropic.APIStatusError as e:
                    if e.status_code == 429:
                        wait_time = (2 ** attempt) * 5
                        print(f"⚠️  Rate limit (429). Waiting {wait_time}s before retry {attempt + 1}/{max_retries}...")
                        time.sleep(wait_time)
                        if attempt == max_retries - 1:
                            raise
                    else:
                        raise

        except anthropic.AuthenticationError as e:
            print(f"❌ Authentication error: Invalid API key")
            print(f"   Error: {e}")
            return None
        except Exception as e:
            print(f"Error processing {pdf_path}: {e}")
            import traceback
            traceback.print_exc()
            return None

    def save_survey_json(self, survey_data: Dict, output_path: str) -> bool:
        """Save survey data to JSON file."""
        try:
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(survey_data, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            print(f"Error saving JSON to {output_path}: {e}")
            return False


# Real surveys are named like 46654A1 (digits + section letter + digits); after
# rename_by_folio.py they carry their folio, which may also be purely numeric.
# Everything else in a course folder (Lista-de-curso, Nomina-de-estudiantes,
# Reporte-por-curso, Planilla, "...-Una-hoja-extra", ...) is not a survey.
IGNORE_SKIP_CODES = False    # set from --ignore-skip-codes: also extract files whose code is 6 (key in by hand) or 9 (discard)
SURVEY_FILENAME_RE = re.compile(r"^(\d+[A-Z]\d+|\d{5,})$")  # 46654A7, or a numeric folio


def is_survey_pdf(pdf_path) -> bool:
    return bool(SURVEY_FILENAME_RE.match(Path(pdf_path).stem))


def find_pending_pdfs(base_dir: str, force: bool = False) -> List[Tuple[str, str]]:
    """Find all PDFs that don't have a corresponding .json (unless force=True)."""
    base_path = Path(base_dir)
    pending = []

    skipped = []
    for pdf_file in base_path.rglob("*.pdf"):
        if not is_survey_pdf(pdf_file):
            continue
        json_file = pdf_file.parent / f"{pdf_file.stem}.json"
        if force or not json_file.exists():
            why = None if IGNORE_SKIP_CODES else skip_reason(pdf_file)
            if why:
                skipped.append((pdf_file.name, why))
                continue
            pending.append((str(pdf_file), str(json_file)))
    if skipped:
        print(f"Skipping {len(skipped)} files by the reviewers' error code (use --ignore-skip-codes to extract them):")
        for name, why in skipped:
            print(f"  {name}: {why}")
    return pending


def find_refresh_pdfs(base_dir: str) -> List[Tuple[str, str]]:
    """Surveys that already have a JSON but whose responses lack `marked_columns` (extracted before the
    mark-evidence rule). Used by --refresh-responses."""
    out = []
    for pdf in Path(base_dir).rglob("*.pdf"):
        js = pdf.with_suffix(".json")
        if not is_survey_pdf(pdf) or not js.exists():
            continue
        try:
            resp = json.loads(js.read_text(encoding="utf-8")).get("responses", [])
        except ValueError:
            continue
        if resp and any("marked_columns" not in r for r in resp):
            out.append((str(pdf), str(js)))
    return sorted(out)


def _make_extractor(api_key: Optional[str]) -> "SurveyExtractor":
    try:
        return SurveyExtractor(api_key=api_key)
    except ValueError as e:
        print(f"\nError: {e}")
        print("Set ANTHROPIC_API_KEY or pass --api-key.")
        sys.exit(1)


def _run_batch(extractor: "SurveyExtractor", pending: List[Tuple[str, str]], delay: float):
    success_count = 0
    error_count = 0
    total_tokens = 0
    total_cost = 0.0

    for i, (pdf_path, json_path) in enumerate(pending, 1):
        print(f"\n[{i}/{len(pending)}] Processing: {Path(pdf_path).name}")

        survey_data = extractor.extract_survey_data(pdf_path)

        if survey_data:
            if extractor.save_survey_json(survey_data, json_path):
                u = survey_data.get("extraction_usage", {})
                total_tokens += u.get("total_tokens", 0)
                total_cost += u.get("cost_usd", 0.0)
                print(f"✓ Saved: {Path(json_path).name}  "
                      f"({u.get('input_tokens', 0)} in / {u.get('output_tokens', 0)} out tokens, "
                      f"${u.get('cost_usd', 0.0):.4f})")
                success_count += 1
            else:
                print(f"✗ Failed to save JSON")
                error_count += 1
        else:
            print(f"✗ Failed to extract data")
            error_count += 1

        if i < len(pending) and delay > 0:
            time.sleep(delay)

        if i % 10 == 0:
            print(f"\n--- Progress: {i}/{len(pending)} ({i/len(pending)*100:.1f}%) ---")
            print(f"    Success: {success_count}, Errors: {error_count}")

    print("\n" + "=" * 70)
    print(f"Total: {len(pending)}  |  Success: {success_count}  |  Errors: {error_count}")
    if pending:
        print(f"Success rate: {success_count/len(pending)*100:.1f}%")
    print(f"Total tokens: {total_tokens:,}  |  Total cost: ${total_cost:.4f}")


# ---------------------------------------------------------------------------
# Message Batches API mode: 50% cheaper, asynchronous (usually done within an hour).
#   --batch    submit pending PDFs (split into batches under the 256 MB request limit)
#   --collect  fetch finished batches and write the JSONs
#   --wait     with --batch: keep collecting until everything is done
# Submitted batches are recorded in <dir>/.extract_batches.json so runs can be resumed.
# ---------------------------------------------------------------------------
BATCH_STATE = ".extract_batches.json"
BATCH_AUTO_THRESHOLD = 200      # a folder with more pending surveys than this runs through the Batches API
BATCH_MAX_BYTES = 180 * 1024 * 1024      # API limit is 256 MB per batch; keep headroom
BATCH_MAX_REQUESTS = 5000


def _state_path(base_dir: str) -> Path:
    base = Path(base_dir)
    return (base if base.is_dir() else base.parent) / BATCH_STATE


def _load_state(base_dir: str) -> Dict:
    path = _state_path(base_dir)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"next_id": 1, "batches": []}


def _save_state(base_dir: str, state: Dict):
    _state_path(base_dir).write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def submit_batches(extractor: "SurveyExtractor", base_dir: str, pending: List[Tuple[str, str]],
                   mode: str = "new") -> int:
    """Submit pending PDFs as one or more batches. Returns the number of PDFs submitted."""
    state = _load_state(base_dir)
    in_flight = {path for b in state["batches"] if not b.get("collected") for path in b["items"].values()}
    todo = [(pdf, js) for pdf, js in pending if pdf not in in_flight]
    if len(todo) < len(pending):
        print(f"Skipping {len(pending) - len(todo)} PDFs already in a submitted, uncollected batch")
    if not todo:
        print("Nothing to submit.")
        return 0

    submitted = 0
    chunk: List[Dict] = []
    items: Dict[str, str] = {}
    size = 0

    def flush():
        nonlocal chunk, items, size, submitted
        if not chunk:
            return
        batch = extractor.client.messages.batches.create(requests=chunk)
        state["batches"].append({"id": batch.id, "created": datetime.now().isoformat(timespec="seconds"),
                                 "items": items, "collected": False, "mode": mode})
        _save_state(base_dir, state)
        submitted += len(chunk)
        print(f"  submitted batch {batch.id}: {len(chunk)} surveys, {size/1e6:.0f} MB "
              f"({submitted}/{len(todo)} total)", flush=True)
        chunk, items, size = [], {}, 0

    for i, (pdf, _json) in enumerate(todo, 1):
        prepared = extractor.prepare_request(pdf, cache_ttl="1h")
        if not prepared:
            continue
        params, _ctx = prepared
        req_size = sum(len(b["source"]["data"]) for b in params["messages"][0]["content"] if b["type"] == "image")
        if chunk and (size + req_size > BATCH_MAX_BYTES or len(chunk) >= BATCH_MAX_REQUESTS):
            flush()
        cid = f"s{state['next_id']:07d}"
        state["next_id"] += 1
        chunk.append({"custom_id": cid, "params": params})
        items[cid] = pdf
        size += req_size
        if i % 20 == 0:
            print(f"  prepared {i}/{len(todo)}", flush=True)
    flush()
    return submitted


def submit_recheck_batches(extractor: "SurveyExtractor", base_dir: str) -> int:
    """Second Batches API job: re-read, with RECHECK_MODEL, only the questions each collected survey had flagged
    as "Múltiples respuestas detectadas" (50% cheaper than synchronous calls). Candidates were recorded in the
    state file while collecting. Returns the number of surveys submitted."""
    state = _load_state(base_dir)
    cands = [p for p in dict.fromkeys(state.get("recheck_candidates", [])) if Path(p).with_suffix(".json").exists()]
    state["recheck_candidates"] = []
    _save_state(base_dir, state)
    if not cands:
        return 0
    chunk: List[Dict] = []
    items: Dict[str, str] = {}
    size = submitted = 0

    def flush():
        nonlocal chunk, items, size, submitted
        if not chunk:
            return
        batch = extractor.client.messages.batches.create(requests=chunk)
        state["batches"].append({"id": batch.id, "created": datetime.now().isoformat(timespec="seconds"),
                                 "items": items, "collected": False, "mode": "recheck"})
        _save_state(base_dir, state)
        submitted += len(chunk)
        print(f"  submitted recheck batch {batch.id}: {len(chunk)} surveys ({submitted}/{len(cands)})", flush=True)
        chunk, items, size = [], {}, 0

    for pdf in cands:
        data = json.loads(Path(pdf).with_suffix(".json").read_text(encoding="utf-8"))
        qs = SurveyExtractor.multiple_mark_questions(data.get("responses", []))
        params = extractor.recheck_params(pdf, qs) if qs else None
        if not params:
            continue
        req_size = sum(len(b["source"]["data"]) for b in params["messages"][0]["content"] if b["type"] == "image")
        if chunk and (size + req_size > BATCH_MAX_BYTES or len(chunk) >= BATCH_MAX_REQUESTS):
            flush()
        cid = f"s{state['next_id']:07d}"
        state["next_id"] += 1
        chunk.append({"custom_id": cid, "params": params})
        items[cid] = pdf
        size += req_size
    flush()
    return submitted


def collect_batches(extractor: "SurveyExtractor", base_dir: str, force: bool = False) -> Tuple[int, bool]:
    """Write JSONs for finished batches. Returns (saved_count, all_done)."""
    state = _load_state(base_dir)
    saved = failed = 0
    tokens, cost = 0, 0.0
    all_done = True
    for b in state["batches"]:
        if b.get("collected"):
            continue
        info = extractor.client.messages.batches.retrieve(b["id"])
        if info.processing_status != "ended":
            c = info.request_counts
            print(f"  {b['id']}: {info.processing_status} (processing={c.processing}, succeeded={c.succeeded}, "
                  f"errored={c.errored})")
            all_done = False
            continue
        for result in extractor.client.messages.batches.results(b["id"]):
            pdf = b["items"].get(result.custom_id)
            if pdf is None:
                continue
            json_path = Path(pdf).with_suffix(".json")
            if result.result.type != "succeeded":
                failed += 1
                print(f"  ✗ {Path(pdf).name}: {result.result.type}")
                continue
            if b.get("mode") == "recheck":
                try:
                    data = json.loads(json_path.read_text(encoding="utf-8"))
                    qs = SurveyExtractor.multiple_mark_questions(data["responses"])
                    extractor.apply_recheck(data, qs, result.result.message, batch=True)
                    if extractor.save_survey_json(data, str(json_path)):
                        saved += 1
                        cost += data["recheck_usage"]["cost_usd"]
                        tokens += data["recheck_usage"]["total_tokens"]
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    print(f"  ✗ {Path(pdf).name}: recheck {e}")
                continue
            refresh = b.get("mode") == "refresh"
            if json_path.exists() and not force and not refresh:
                continue
            message = result.result.message
            ctx = extractor.context_for(pdf)
            try:
                data = extractor.build_survey_data(extractor.response_text(message), ctx, message.usage, batch=True)
            except Exception as e:
                failed += 1
                print(f"  ✗ {Path(pdf).name}: {e}")
                continue
            if data and extractor.recheck_enabled and extractor.multiple_mark_questions(data.get("responses", [])):
                state.setdefault("recheck_candidates", []).append(pdf)   # re-read later in one cheaper batch
            if data and refresh:
                # keep everything already in the JSON (metadata, folio, rename provenance); replace answers only
                try:
                    existing = json.loads(json_path.read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    failed += 1
                    print(f"  ✗ {Path(pdf).name}: cannot read existing JSON")
                    continue
                existing["responses"] = data["responses"]
                existing["reextraction_usage"] = data["extraction_usage"]
                if "recheck_usage" in data:
                    existing["recheck_usage"] = data["recheck_usage"]
                    existing.setdefault("metadata", {})["recheck"] = data["metadata"].get("recheck")
                existing.setdefault("metadata", {})["responses_refreshed"] = datetime.now().strftime("%Y-%m-%d")
                SurveyExtractor.add_review_flags(existing["metadata"], existing["responses"])
                data = existing
                data["extraction_usage"] = existing.get("extraction_usage", data["reextraction_usage"])
                u = data["reextraction_usage"]
                if extractor.save_survey_json(data, str(json_path)):
                    tokens += u["total_tokens"]
                    cost += u["cost_usd"]
                    saved += 1
                else:
                    failed += 1
                continue
            if data and extractor.save_survey_json(data, str(json_path)):
                u = data["extraction_usage"]
                tokens += u["total_tokens"]
                cost += u["cost_usd"]
                saved += 1
            else:
                failed += 1
        b["collected"] = True
        b["failed"] = failed
        _save_state(base_dir, state)
        print(f"  collected {b['id']}")
    print(f"Collected: saved={saved} failed={failed}  tokens={tokens:,}  cost=${cost:.4f} (batch pricing)")
    if failed:
        print("Failed/expired surveys have no JSON; run --batch again to resubmit them.")
    return saved, all_done


def process_single_survey(pdf_path: str, api_key: Optional[str] = None, force: bool = False):
    """Process a single PDF file."""
    pdf = Path(pdf_path)
    if not pdf.exists():
        print(f"Error: File not found: {pdf_path}")
        sys.exit(1)

    if not is_survey_pdf(pdf):
        print(f"Skipping {pdf.name}: not a survey file (expected name like 46654A1.pdf)")
        return

    json_path = pdf.parent / f"{pdf.stem}.json"

    why = None if IGNORE_SKIP_CODES else skip_reason(pdf)
    if why:
        print(f"Skipping {pdf.name}: {why} (use --ignore-skip-codes to extract it anyway)")
        return

    if not force and json_path.exists():
        print(f"Already processed: {json_path.name}  (use --force to reprocess)")
        return

    print("=" * 70)
    print(f"Processing single file: {pdf.name}")
    print("=" * 70)

    extractor = _make_extractor(api_key)
    survey_data = extractor.extract_survey_data(pdf_path)

    if survey_data:
        if extractor.save_survey_json(survey_data, str(json_path)):
            print(f"\n✓ Saved: {json_path.name}")
        else:
            print("\n✗ Failed to save JSON")
    else:
        print("\n✗ Failed to extract data")


def process_all_surveys(base_dir: str, api_key: Optional[str] = None,
                        max_files: Optional[int] = None, delay: float = 1.0,
                        force: bool = False):
    """Process all pending survey PDFs in a directory."""
    print("=" * 70)
    print("Survey PDF Extraction")
    print("=" * 70)

    print("\nScanning for pending PDFs...")
    pending = find_pending_pdfs(base_dir, force=force)

    if not pending:
        print("No pending PDFs found. All surveys have been processed!")
        return

    print(f"Found {len(pending)} PDFs to process")

    if max_files:
        pending = pending[:max_files]
        print(f"Limiting to first {max_files} files")

    extractor = _make_extractor(api_key)

    print("\nStarting processing...")
    print("-" * 70)

    _run_batch(extractor, pending, delay)


def assign_folios_for(target: str) -> None:
    """Final step for a finished curso folder: give a folio to the surveys without one (see assign_folios.py).
    Runs on every folder under `target` whose PDFs all have a JSON; unfinished folders are left for later."""
    from assign_folios import process, roster_folios
    base = Path(target)
    folders = sorted({p.parent for p in base.rglob("*.json")}) if base.is_dir() else []
    if not folders:
        return
    used = roster_folios()
    for folder in folders:
        if find_pending_pdfs(str(folder)):
            print(f"Folios: {folder.name} still has surveys pending, skipped")
            continue
        process(folder, used, dry=False, force=False)


def main():
    global ACTIVE_MODEL, IGNORE_SKIP_CODES
    import argparse

    parser = argparse.ArgumentParser(
        description="Extract survey data from PDF files to JSON format.\n"
                    "Pass a file to process one, a folder to process all pending, "
                    "or nothing to process all pending in ./digitalizadas.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="/Users/sergiotorres/code/focus/digitalizadas",
        help="PDF file or directory to process (default: ./digitalizadas)",
    )
    parser.add_argument("--api-key", help="Anthropic API key (or set ANTHROPIC_API_KEY)")
    parser.add_argument("--max-files", type=int, help="Max files to process (directory mode)")
    parser.add_argument("--test", action="store_true", help="Process only 3 files (directory mode)")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="Seconds between requests (default: 1.0)")
    parser.add_argument("--force", action="store_true",
                        help="Reprocess even if JSON already exists")
    parser.add_argument("--batch", action="store_true",
                        help="Submit pending PDFs via the Batches API (50%% cheaper, asynchronous)")
    parser.add_argument("--collect", action="store_true",
                        help="Collect finished batches and write their JSONs")
    parser.add_argument("--refresh-responses", action="store_true",
                        help="With --batch: re-extract surveys whose JSON lacks `marked_columns` and replace only "
                             "their `responses` (metadata, folio and rename info are kept)")
    parser.add_argument("--model", choices=sorted(MODEL_PRICING),
                        help=f"Claude model to use (default: {MODEL_ID})")
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"],
                        help="Reasoning effort for the model (default: the model's own default, high). "
                             "Lower = cheaper and faster")
    parser.add_argument("--no-recheck", action="store_true",
                        help=f"Skip the second look: by default questions read as \"Múltiples respuestas detectadas\" "
                             f"are re-read alone with {RECHECK_MODEL}")
    parser.add_argument("--sync", action="store_true",
                        help=f"Force the synchronous API even when more than {BATCH_AUTO_THRESHOLD} surveys are pending "
                             "(by default big folders use the Batches API, 50%% cheaper)")
    parser.add_argument("--ignore-skip-codes", action="store_true",
                        help="Also extract files whose reviewers' error code is 6 (key in by hand) or 9 (discard)")
    parser.add_argument("--no-folios", action="store_true",
                        help="Do not assign folios (metadata.folio_asignado) to surveys without one when a folder finishes")
    parser.add_argument("--wait", action="store_true",
                        help="With --batch: poll and collect until all batches finish")

    args = parser.parse_args()
    SurveyExtractor.effort = args.effort
    SurveyExtractor.recheck_enabled = not args.no_recheck
    ACTIVE_MODEL = args.model or MODEL_ID
    IGNORE_SKIP_CODES = args.ignore_skip_codes

    if args.test:
        args.max_files = 3
        print("TEST MODE — processing only 3 files")

    # Big jobs default to the Batches API (50% cheaper). --refresh-responses on a folder only exists as a batch job.
    if os.path.isdir(args.target) and not (args.batch or args.collect):
        if args.refresh_responses:
            args.batch = args.wait = True
        elif not args.sync:
            n_pending = len(find_pending_pdfs(args.target, force=args.force))
            if args.max_files:
                n_pending = min(n_pending, args.max_files)
            if n_pending > BATCH_AUTO_THRESHOLD:
                print(f"{n_pending} surveys pending (> {BATCH_AUTO_THRESHOLD}): using the Batches API "
                      f"(50% cheaper, results usually within an hour). Pass --sync to use the synchronous API.")
                args.batch = args.wait = True

    if args.batch or args.collect:
        extractor = _make_extractor(args.api_key)
        if args.batch:
            if os.path.isfile(args.target):
                pdf = Path(args.target)
                pending = [(str(pdf), str(pdf.with_suffix(".json")))] if is_survey_pdf(pdf) else []
                pending = [x for x in pending if args.force or not Path(x[1]).exists()]
            elif args.refresh_responses:
                pending = find_refresh_pdfs(args.target)
            else:
                pending = find_pending_pdfs(args.target, force=args.force)
            if args.max_files:
                pending = pending[:args.max_files]
            print(f"{len(pending)} surveys to submit via Batches API (~50% cheaper, async)")
            n = submit_batches(extractor, args.target, pending, mode="refresh" if args.refresh_responses else "new")
            print(f"Submitted {n} surveys. Collect later with: extract_all_surveys.py {args.target} --collect")
        if args.collect or args.wait:
            while True:
                _saved, done = collect_batches(extractor, args.target, force=args.force)
                if done and extractor.recheck_enabled:
                    n_re = submit_recheck_batches(extractor, args.target)
                    if n_re:
                        print(f"Submitted a recheck batch for {n_re} surveys with multiple marks "
                              f"({RECHECK_MODEL}, batch pricing)." + ("" if args.wait else
                              f" Collect later with: extract_all_surveys.py {args.target} --collect"))
                        done = False
                if done or not args.wait:
                    break
                time.sleep(60)
            if done and not args.no_folios:
                assign_folios_for(args.target)
        return

    if args.refresh_responses and not args.batch and os.path.isfile(args.target):
        pdf = Path(args.target)
        js = pdf.with_suffix(".json")
        if not js.exists() or not is_survey_pdf(pdf):
            print(f"Nothing to refresh: {js.name} not found or not a survey file")
            sys.exit(1)
        extractor = _make_extractor(args.api_key)
        data = extractor.extract_survey_data(str(pdf))
        if not data:
            print("✗ Failed to extract data")
            sys.exit(1)
        existing = json.loads(js.read_text(encoding="utf-8"))
        existing["responses"] = data["responses"]
        existing["reextraction_usage"] = data["extraction_usage"]
        existing.setdefault("metadata", {})["responses_refreshed"] = datetime.now().strftime("%Y-%m-%d")
        SurveyExtractor.add_review_flags(existing["metadata"], existing["responses"])
        extractor.save_survey_json(existing, str(js))
        u = data["extraction_usage"]
        print(f"✓ Refreshed responses in {js.name} ({u['total_tokens']} tokens, ${u['cost_usd']:.4f}); metadata kept")
        return

    if os.path.isfile(args.target):
        process_single_survey(args.target, api_key=args.api_key, force=args.force)
    elif os.path.isdir(args.target):
        process_all_surveys(
            base_dir=args.target,
            api_key=args.api_key,
            max_files=args.max_files,
            delay=args.delay,
            force=args.force,
        )
        if not args.no_folios:
            assign_folios_for(args.target)
    else:
        print(f"Error: Not a valid file or directory: {args.target}")
        sys.exit(1)


if __name__ == "__main__":
    main()
