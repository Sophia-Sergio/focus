---
name: review-page
description: Build and update the survey review artifact (scan on the left, extracted answers on the right) for a folder or a list of PDFs. Use whenever the user asks for a revision/review artifact of extracted TRT surveys.
---

# Survey review page

Generator: `2026-09/scripts/build/build_review_page.py` (never rebuild the layout by hand).

- One folder: `python3 2026-09/scripts/build/build_review_page.py "2026-09/pdfs/<REGION>/<school>/<class>"` → `2026-09/review/<class>/index.html` + `img/`.
- Mixed list of PDFs (fix verification): `--list 2026-09/review/_revision_list.json --before <dir with old JSONs> --title "<title>"`. The list is `{"pdfs": [...], "A": [...], "B": [...]}`; back up the old JSONs first so the page can show before → after.
- Output is git-ignored. Create/update the artifact with `publish_files` (index.html + img/*.jpg; on update, only index.html changes). Say "created/updated", never "published". The page needs `<meta name="claude:search">` (already in the generator HEAD).

## Every review page must have (do not drop these)

1. **Scroll sync:** scrolling the scanned pages scrolls the answers panel and highlights the active page's group (`syncAnswers()`); the answers table has a header row per scanned page ("Pág. N · preguntas a–b").
   - Extractions with `meta.pages_skipped` use `FORM`/`sheets()`: sheets whose rows are all "Hoja faltante" are dropped, the rest map in order onto the kept pages after the cover; extra trailing pages stay on the last group. Check every survey maps (group count ≤ kept pages − 1) or sync silently does nothing.
   - Older JSONs use `PAGE_STARTS` keyed by `type|page count`; a new form type needs its scans checked before adding ranges.
2. **"Revisada" checkbox** in the header with a running "n / N revisadas" counter, ☑/☐ in the survey dropdown, and a `revisada` column in the exported CSV (state in localStorage, key `review:<title>`).
3. Ok / error buttons, note box, "Datos extraídos" collapsible card, skipped pages dimmed with "omitida: motivo".
4. In `--list` mode, a **"Problema en la hoja"** card per survey: error code and meaning, the sheet's comment and FOCUS observation, why it is in the review, what should be seen if the fix worked, and a before → after table with changed answers.

Error codes and page rules: `scripts/extraction/page_rules.py`, `2026-09/error_codes.csv`.
