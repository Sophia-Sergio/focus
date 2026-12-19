#!/usr/bin/env python3
"""Build a local survey review page for one folder of extracted surveys.

Usage:
    python3 2026-09/scripts/build/build_review_page.py [FOLDER] [--out DIR] [--dpi 110]

FOLDER defaults to "2026-09/pdfs/BIOBÍO/Colegio Edward/4A". For every <name>.json that has a
<name>.pdf next to it, renders the PDF pages to JPEG and writes <out>/index.html (default
2026-09/review/<folder name>/): page images on the left, extracted metadata + answers on the right,
Prev/Next, keyboard arrows, and per-survey OK / flagged status (saved in the browser, exportable to CSV).
Everything is local; the folder contains scans of students, so it is git-ignored.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import pdf2image

REPO = Path(__file__).resolve().parents[3]
DEFAULT_FOLDER = REPO / "2026-09" / "pdfs" / "BIOBÍO" / "Colegio Edward" / "4A"

HEAD = r"""<title>Revisión de encuestas</title>
<meta name="claude:search" content="Visor de revisión de encuestas escaneadas. A la izquierda se ven las páginas del escaneo y a la derecha las respuestas extraídas, agrupadas por página; se navega encuesta por encuesta, se marca cada una como correcta o con error, se escribe una nota y se exporta la revisión como CSV. Parecido a un visor de formularios o a una hoja de revisión de datos.">
<meta name="claude:viewport-fit-sides" content="cover">
<style>
:root{--bg:#f6f5f2;--panel:#fff;--ink:#1c1b19;--muted:#6b6962;--line:#e2dfd8;--accent:#2f5d50;--accent-ink:#fff;
--ok:#1f7a4d;--ok-bg:#e3f3ea;--warn:#b4561b;--warn-bg:#fbeadc;--bad:#b3261e;--bad-bg:#fbe3e1;--row:#f1efe9}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#161614;--panel:#201f1c;--ink:#ecebe6;--muted:#a09d94;--line:#34322d;--accent:#7fc4ad;--accent-ink:#10231d;
--ok:#6fd0a0;--ok-bg:#183326;--warn:#f0a56a;--warn-bg:#3a2a1a;--bad:#f2928b;--bad-bg:#3b1f1d;--row:#292824;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#161614;--panel:#201f1c;--ink:#ecebe6;--muted:#a09d94;--line:#34322d;--accent:#7fc4ad;--accent-ink:#10231d;
--ok:#6fd0a0;--ok-bg:#183326;--warn:#f0a56a;--warn-bg:#3a2a1a;--bad:#f2928b;--bad-bg:#3b1f1d;--row:#292824;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
body::before{content:"";position:fixed;inset:0 0 auto;height:env(safe-area-inset-top,0px);z-index:10;background:var(--panel)}
header{position:sticky;top:env(safe-area-inset-top,0px);z-index:5;background:var(--panel);border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center;padding-block:10px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));flex-wrap:wrap}
h1{font-size:15px;margin:0;font-weight:650}
.sp{flex:1}
.count{font-variant-numeric:tabular-nums;color:var(--muted)}
button{font:inherit;border:1px solid var(--line);background:var(--panel);color:var(--ink);padding:7px 14px;border-radius:8px;cursor:pointer}
button:hover{border-color:var(--accent)}
button.primary{background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:600}
button.ok{background:var(--ok-bg);color:var(--ok);border-color:var(--ok)}
button.flag{background:var(--warn-bg);color:var(--warn);border-color:var(--warn)}
button:disabled{opacity:.4;cursor:default}
select{font:inherit;padding:6px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--ink);max-width:230px}
.bar{height:4px;background:var(--line)}.bar i{display:block;height:100%;background:var(--accent);width:0}
main{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:16px;padding-block:16px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));max-width:1500px;margin:0 auto}
@media (max-width:900px){main{grid-template-columns:1fr}}
.card{min-width:0;background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.card h2{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);margin:0;padding:10px 14px;border-bottom:1px solid var(--line)}
.tabs{display:flex;gap:6px;padding:10px 14px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.tabs button{padding:4px 10px}.tabs button.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.scan{max-height:calc(100dvh - 190px);overflow:auto;padding:10px;background:var(--row)}
.scan img{display:block;width:100%;height:auto;border-radius:4px;cursor:zoom-in;background:#fff}
.scan.zoom img{width:190%;cursor:zoom-out}
.meta{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;padding:12px 14px;margin:0}
.meta dt{color:var(--muted)}.meta dd{margin:0;font-weight:560;overflow-wrap:anywhere}
.chips{display:flex;gap:6px;flex-wrap:wrap;padding:0 14px 12px}
.chip{padding:2px 9px;border-radius:999px;font-size:12px;border:1px solid var(--line);background:var(--row)}
.chip.ok{background:var(--ok-bg);color:var(--ok);border-color:transparent}.chip.warn{background:var(--warn-bg);color:var(--warn);border-color:transparent}.chip.bad{background:var(--bad-bg);color:var(--bad);border-color:transparent}
table{width:100%;border-collapse:collapse}
th,td{padding:5px 14px;text-align:left;border-top:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;position:sticky;top:0;background:var(--panel)}
td.q{width:44px;color:var(--muted);font-variant-numeric:tabular-nums}
td.a{white-space:nowrap}
.ans{display:inline-block;min-width:20px;text-align:center;border-radius:6px;padding:0 6px;background:var(--row);font-weight:650;margin-right:6px}
tr.nul td{background:var(--bad-bg)}tr.nul .ans{background:transparent;color:var(--bad)}
.note{color:var(--warn);font-size:12px}
.rev{padding:12px 14px;display:grid;gap:8px}
textarea{width:100%;min-height:60px;font:inherit;padding:8px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink);resize:vertical}
.right{display:grid;gap:16px;align-content:start;min-width:0}
.csv{width:100%;min-height:150px;font:12px ui-monospace,monospace;white-space:pre}
.exp{padding:12px 14px;display:grid;gap:8px}
.answers{max-height:60vh;overflow:auto}
kbd{font:11px ui-monospace,monospace;border:1px solid var(--line);border-radius:4px;padding:0 4px;color:var(--muted)}
.hint{color:var(--muted);font-size:12px;padding:0 14px 12px}
details.card>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 14px;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:600;user-select:none}
details.card>summary::-webkit-details-marker{display:none}
details.card>summary::before{content:"▸";display:inline-block;transition:transform .15s}
details.card[open]>summary::before{transform:rotate(90deg)}
details.card[open]>summary{border-bottom:1px solid var(--line)}
details.card>summary:hover{color:var(--ink)}
summary .sum{text-transform:none;letter-spacing:0;color:var(--ink);font-size:14px}
summary .chips{padding:0;margin-left:auto;text-transform:none;letter-spacing:0;font-weight:400}
.pgimg{position:relative;margin-bottom:14px}.pgimg:last-child{margin-bottom:0}
.sheetbody{padding:12px 14px;display:grid;gap:12px}.sheetbody ul{margin:4px 0 0;padding-left:20px}.sheetbody p{margin:6px 0 0}
.sheetbody table td,.sheetbody table th{padding:4px 10px}.pgimg.skip img{opacity:.45;filter:grayscale(1)}.pgimg.skip .pgtag{background:var(--warn-bg);color:var(--warn);border-color:transparent}
.chk{display:inline-flex;gap:6px;align-items:center;font-weight:600;cursor:pointer;white-space:nowrap}.chk input{width:18px;height:18px;cursor:pointer}
.pgtag{position:absolute;top:8px;left:8px;z-index:1;background:var(--panel);color:var(--muted);font-size:11px;padding:1px 8px;border-radius:999px;border:1px solid var(--line)}
.scan img{aspect-ratio:auto 935/1210}
tr.pg td{background:var(--row);color:var(--muted);font-size:11px;font-weight:650;letter-spacing:.06em;text-transform:uppercase;border-top:2px solid var(--accent);padding:6px 14px}
tr.pg.on td{background:var(--accent);color:var(--accent-ink)}
tr.act:not(.pg):not(.nul) td{background:color-mix(in srgb,var(--accent) 9%,transparent)}
</style>
"""

BODY = r"""<header>
  <h1 id="title"></h1>
  <span class="count" id="count"></span>
  <select id="jump" aria-label="Ir a encuesta"></select>
  <label class="chk"><input type="checkbox" id="reviewed"> Revisada</label><span class="count" id="revcount"></span>
  <span class="sp"></span>
  <button id="prev">← Anterior</button>
  <button id="next" class="primary">Siguiente →</button>
  <button id="export">Exportar revisión</button>
</header>
<div class="bar"><i id="bar"></i></div>
<main>
  <section class="card" id="exportcard" hidden style="grid-column:1/-1">
    <h2>Revisión (CSV)</h2>
    <div class="exp">
      <textarea class="csv" id="csv" readonly></textarea>
      <div style="display:flex;gap:8px;align-items:center"><button id="copy" class="primary">Copiar</button><span class="count" id="copied"></span><span class="sp"></span><button id="closeexp">Cerrar</button></div>
    </div>
  </section>
  <section class="card">
    <h2>Escaneo</h2>
    <div class="scan" id="scan"></div>
  </section>
  <div class="right">
    <details class="card" id="datos">
      <summary><span>Datos extraídos</span><span class="sum" id="sum"></span><span class="chips" id="chips"></span></summary>
      <dl class="meta" id="meta"></dl>
    </details>
    <details class="card" id="sheet" hidden open>
      <summary><span>Problema en la hoja</span><span class="sum" id="sheetsum"></span></summary>
      <div class="sheetbody" id="sheetbody"></div>
    </details>
    <section class="card">
      <h2>Respuestas</h2>
      <div class="answers"><table><thead><tr><th>#</th><th>Respuesta</th><th>Pregunta / notas</th></tr></thead><tbody id="rows"></tbody></table></div>
    </section>
    <section class="card">
      <h2>Revisión</h2>
      <div class="rev">
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button id="markok" class="ok">✓ Correcta (O)</button>
          <button id="markflag" class="flag">⚑ Con error (F)</button>
          <button id="clear">Limpiar</button>
        </div>
        <textarea id="note" placeholder="Nota (p. ej. 'P19 es 3, no 2')"></textarea>
      </div>
      <div class="hint"><kbd>←</kbd> <kbd>→</kbd> navegar · <kbd>O</kbd> correcta y siguiente · <kbd>F</kbd> marcar error · clic en la imagen para ampliar</div>
    </section>
  </div>
</main>
<script>
const DATA = __DATA__;
const FOLDER = DATA.folder, S = DATA.surveys;
const SC1 = ["No es cierto","Poco cierto","Bastante cierto","Muy cierto"], SC2 = ["Nunca","Rara vez","A veces","Siempre"];
const KEY = "review:" + FOLDER;
let state = {}; try { state = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} };
let idx = 0, page = 0;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const st = s => state[s.id] || {};

// TEST-A: certainty (SC1) first, up to scale1_end, then frequency (SC2). TEST-B: frequency first (questions 1-19), then certainty.
function label(s, q) {
  if (s.meta.type === "TEST-B") return q <= 19 ? SC2 : SC1;
  return q <= s.scale1_end ? SC1 : SC2;
}
function render() {
  const s = S[idx], r = st(s);
  $("reviewed").checked = !!r.checked; updRev();
  $("title").textContent = FOLDER;
  $("count").textContent = `Encuesta ${idx + 1} / ${S.length} · ${s.id}` + (s.where ? " · " + s.where : "");
  const done = S.filter(x => st(x).status).length;
  $("bar").style.width = (done / S.length * 100) + "%";
  $("prev").disabled = idx === 0; $("next").disabled = idx === S.length - 1;
  $("jump").value = idx;
  // pages
  const skipped = Object.fromEntries((s.meta.pages_skipped || []).map(x => [x.page, x.reason]));
  $("scan").innerHTML = s.pages.map((p, i) => `<div class="pgimg${skipped[i + 1] ? " skip" : ""}" data-i="${i}"><span class="pgtag">Pág. ${i + 1}${skipped[i + 1] ? " · omitida: " + esc(skipped[i + 1]) : ""}</span><img loading="lazy" src="${p}" alt=""></div>`).join("");
  $("scan").querySelectorAll("img").forEach(im => { im.onload = syncAnswers; });
  $("scan").scrollTop = 0;
  // meta
  const m = s.meta, rows = [
    ["Archivo", s.file + (m.original_filename && m.original_filename !== s.file ? ` <span style="color:var(--muted)">(antes ${esc(m.original_filename)})</span>` : "")],
    ["Folio", esc(m.final_folio || m.folio || "—") + (m.folio_source ? ` <span style="color:var(--muted)">(${m.folio_source === "assigned" ? "asignado" : "impreso"})</span>` : "")],
    ["Nombre", esc(m.student_name)], ["RUN", esc(m.student_run ?? "—")],
    ["Sexo", ({1:"Hombre",2:"Mujer",3:"Prefiero no decir"})[m.student_gender] ?? "—"],
    ["Edad", esc(m.student_age ?? "—")], ["Fecha", esc(m.date ?? "—")], ["Tipo", esc(m.type ?? "—")],
    ["Cursos / rango", esc((m.school_name || "") + " · " + (m.grade_folder || "") + " · " + (m.grade_range || ""))],
    ...(m.form_header ? [["Encabezado", esc(m.form_header)]] : []),
    ...(m.form_group ? [["Grupo", m.form_group === "TRT" ? "TRT (tratamiento)" : "CTR (control)"]] : []),
    ...(m.error_code ? [["Código de error", esc(m.error_code + " · " + (m.error_label || "") + (m.error_note ? " — " + m.error_note : ""))]] : []),
    ...((m.pages_skipped || []).length ? [["Páginas omitidas", (m.pages_skipped || []).map(x => "pág. " + x.page + " (" + esc(x.reason) + ")").join("; ")]] : []),
    ...(s.usage ? [["Modelo", esc(s.usage.model || "—")], ["Costo", usd(s)]] : []),
  ];
  renderSheet(s);
  $("sum").textContent = m.student_name || ""; $("meta").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
  const nulls = s.responses.filter(x => x.answer == null).length;
  const chips = [
    m.folio_printed ? ["Folio impreso", "ok"] : ["Sin folio impreso", "warn"],
    m.valid_rut ? ["RUN válido", "ok"] : ["RUN no válido / vacío", "warn"],
    nulls ? [`${nulls} sin respuesta válida`, "bad"] : ["50 respuestas OK".replace("50", s.responses.length), "ok"],
    ...(m.recheck ? [[`Repaso ${esc(m.recheck.model || "")}: ${m.recheck.resolved.length} de ${m.recheck.questions.length} resueltas`, m.recheck.resolved.length ? "ok" : "warn"]] : []),
    ...(m.revisar || []).map(r => ["Revisar: " + r + (r === "marca encontrada" && (m.revisar_preguntas || []).length ? " (P" + m.revisar_preguntas.join(", P") + ")" : ""), "warn"]),
  ];
  $("chips").innerHTML = chips.map(([t, c]) => `<span class="chip ${c}">${t}</span>`).join("");
  // answers
  $("rows").innerHTML = s.responses.map(x => {
    const hdr = groupHeader(s, +x.question);
    const q = +x.question, sc = label(s, q), a = x.answer;
    return hdr + `<tr class="${a == null ? "nul" : ""}"><td class="q">${q}</td><td class="a"><span class="ans">${a ?? "—"}</span>${a != null ? sc[a - 1] : ""}</td><td>${x.notes ? `<span class="note">${esc(x.notes)}</span>` : ""}${recheckTag(s, x)}</td></tr>`;
  }).join("");
  // review
  $("note").value = r.note || "";
  $("markok").style.outline = r.status === "ok" ? "2px solid var(--ok)" : "";
  $("markflag").style.outline = r.status === "flag" ? "2px solid var(--warn)" : "";
  syncAnswers();
}
// First question printed on each scanned page (page 1 is the cover), keyed by "type|number of pages". Checked by eye on the scans.
// 4A: 5 pages, 50 questions. 6A: 6 pages, 68 questions (TEST-A starts with the agreement scale, TEST-B with the frequency scale).
const PAGE_STARTS = {
  "TEST-A|5": [1, 17, 32, 42], "TEST-B|5": [1, 16, 26, 41],
  "TEST-A|6": [1, 17, 32, 47, 60], "TEST-B|6": [1, 16, 26, 41, 56],
  "TEST-A|7": [1, 17, 32, 42],     // 5°-6° sheet with two covers + consent page first (47625A1): questions start on page 4
  "TEST-B|8": [1, 16, 26, 41, 56],
  "TEST-A|8": [1, 17, 32, 47, 60],  // 7°-8° sheet with a second cover and the consent page first: questions start on page 4  // 7°-8° sheet with a blank page and a repeated 56-68 sheet at the end
};
const PAGE_OFFSET = { "TEST-A|8": 2, "TEST-A|7": 2 };   // scanned pages before the first question page, beyond the usual cover
// Original page numbers that were sent to the model (extractions made with the page rules list the ones they skipped).
function keptPages(s) { const sk = (s.meta.pages_skipped || []).map(x => x.page); return s.pages.map((_, i) => i + 1).filter(p => !sk.includes(p)); }
function renderSheet(s) {
  const el = $("sheet"), sh = s.sheet;
  if (!sh) { el.hidden = true; return; }
  el.hidden = false;
  const m = s.meta, b = s.before || {};
  $("sheetsum").innerHTML = `<span class="chip warn" style="margin-right:6px">${sh.code ? "Código " + esc(sh.code) : "Sin código en la hoja"}</span><span style="text-transform:none;letter-spacing:0;color:var(--ink);font-weight:400">${esc(sh.label || "")}</span>`;
  const rows = [["Archivo", esc(s.file) + " · " + esc(s.where || "")], ["Páginas en el PDF", esc(String(s.pages.length))]];
  if (sh.comentario) rows.push(["Comentario de la hoja", esc(sh.comentario)]);
  if (sh.observacion) rows.push(["Observación FOCUS", esc(sh.observacion)]);
  rows.push(["Motivo en esta revisión", esc(sh.reason)]);
  const li = a => "<ul>" + a.map(x => "<li>" + x + "</li>").join("") + "</ul>";
  const skippedTxt = (m.pages_skipped || []).map(x => `pág. ${x.page} (${esc(x.reason)})`).join("; ") || "ninguna";
  const cmp = [
    ["Preguntas totales", b.total_questions, m.total_questions],
    ["Rango del formulario", b.grade_range, m.form_grade_range || m.grade_range],
    ["Tipo", b.type, m.type],
    ["Grupo / encabezado", b.form_header ? b.form_header : "no se leía", (m.form_group || "—") + " · " + (m.form_header || "—")],
    ["Páginas omitidas", "ninguna", skippedTxt],
    ["Respuestas sin valor", b.nulls, s.responses.filter(x => x.answer == null).length],
  ].map(([k, x, y]) => `<tr><td>${k}</td><td>${esc(x ?? "—")}</td><td>${String(y) === String(x) ? esc(y ?? "—") : "<b>" + esc(y ?? "—") + "</b>"}</td></tr>`).join("");
  const ch = s.changes || [];
  const chTxt = ch.length ? `<p><b>${ch.length}</b> respuestas cambiaron respecto de la extracción anterior (pregunta: antes → ahora): ${ch.map(c => `P${c.q}: ${c.old ?? "—"}→${c.new ?? "—"}`).join(", ")}.</p>`
                          : `<p>Ninguna respuesta cambió respecto de la extracción anterior (misma numeración de preguntas).</p>`;
  $("sheetbody").innerHTML = `<dl class="meta" style="padding:0">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    <div><b>Qué debería verse si el arreglo funcionó</b>${li(sh.expect)}</div>
    <div><b>Antes → ahora</b><table><thead><tr><th>Dato</th><th>Antes</th><th>Ahora</th></tr></thead><tbody>${cmp}</tbody></table>${chTxt}</div>`;
}
function pageOffset(s) { return PAGE_OFFSET[s.meta.type + "|" + s.pages.length] || 0; }
// Question sheets of each form (first question of each sheet). Extractions with `pages_skipped` use these: sheets the reviewers marked
// as missing (rows noted "Hoja faltante") have no scan page, so they are dropped and the rest map in order onto the kept pages after the cover.
const FORM = {"TEST-A|50": [1,17,32,42], "TEST-B|50": [1,16,26,41], "TEST-A|68": [1,17,32,47,60], "TEST-B|68": [1,16,26,41,56]};
function sheets(s) {
  const full = FORM[s.meta.type + "|" + s.meta.total_questions]; if (!full) return null;
  const miss = new Set(s.responses.filter(r => /faltante/i.test(r.notes || "")).map(r => +r.question));
  return full.map((q, i) => ({q, end: (full[i + 1] ?? s.meta.total_questions + 1) - 1})).filter(g => { for (let k = g.q; k <= g.end; k++) if (!miss.has(k)) return true; return false; });
}
function pageStarts(s) {
  if (s.meta.pages_skipped) { const g = sheets(s); return g && g.length <= keptPages(s).length - 1 ? g.map(x => x.q) : null; }
  return PAGE_STARTS[s.meta.type + "|" + s.pages.length] || null;
}
function groupHeader(s, q) {
  const st = pageStarts(s); if (!st) return "";
  const k = st.indexOf(q); if (k < 0) return "";
  const end = s.meta.pages_skipped ? sheets(s)[k].end : (st[k + 1] ?? s.responses.length + 1) - 1;
  const pg = s.meta.pages_skipped ? keptPages(s)[k + 1] : k + 2 + pageOffset(s);
  return `<tr class="pg" data-pg="${pg - 1}"><td colspan="3">Pág. ${pg} · preguntas ${q}–${end}</td></tr>`;
}
// Keep the answers panel in step with the scan: the page at the reference line picks the group; position inside the page maps to position inside the group.
function syncAnswers() {
  const sc = $("scan"), box = document.querySelector(".answers");
  const imgs = [...sc.querySelectorAll(".pgimg")], heads = [...box.querySelectorAll("tr.pg")];
  if (!imgs.length) return;
  const ref = sc.clientHeight * 0.3, scTop = sc.getBoundingClientRect().top;
  let cur = imgs[0], t = 0;
  for (const im of imgs) { const r = im.getBoundingClientRect(), rel = r.top - scTop; if (rel <= ref) { cur = im; t = Math.min(1, Math.max(0, (ref - rel) / (r.height || 1))); } }
  const idx = +cur.dataset.i;
  let g = -1;
  box.querySelectorAll("#rows tr").forEach(tr => { if (tr.classList.contains("pg")) { g = +tr.dataset.pg; tr.classList.toggle("on", g === idx); } else tr.classList.toggle("act", g === idx); });
  if (!heads.length) return;
  const bTop = box.getBoundingClientRect().top - box.scrollTop;
  // Pages without a group of their own (blank or repeated sheets after the last group) stay on the last group, at its end.
  const prior = heads.filter(h => +h.dataset.pg <= idx), head = prior[prior.length - 1];
  if (!head) { box.scrollTop = 0; return; }
  if (+head.dataset.pg < idx) t = 1;
  const thH = box.querySelector("thead").offsetHeight;
  const y = head.getBoundingClientRect().top - bTop;
  const next = heads.find(h => +h.dataset.pg === +head.dataset.pg + 1);
  const end = next ? next.getBoundingClientRect().top - bTop : box.querySelector("table").offsetHeight;
  box.scrollTop = y - thH + t * Math.max(0, end - y + thH - box.clientHeight);
}
let syncTick = false;
function recheckTag(s, x) {
  const rc = s.meta.recheck;
  if (x.recheck) return ` <span class="chip ok" title="Antes: ${esc(JSON.stringify(x.recheck.before))}">↻ corregida por ${esc((x.recheck.model || "").replace("claude-", ""))} (antes: múltiples en ${((x.recheck.before || {}).marked_columns || []).join(" y ")})</span>`;
  if (rc && (rc.questions || []).includes(String(x.question))) return ` <span class="chip warn">↻ repasada con ${esc((rc.model || "").replace("claude-", ""))}, sigue inválida</span>`;
  return "";
}
function usd(s) {
  const a = s.usage.cost_usd || 0, b = s.reusage ? s.reusage.cost_usd || 0 : 0, c = s.recheck ? s.recheck.cost_usd || 0 : 0;
  const mut = t => ` <span style="color:var(--muted)">(${t})</span>`;
  return "$" + (a + b + c).toFixed(4) + mut(`extracción $${a.toFixed(4)}` + (b ? ` + re-extracción $${b.toFixed(4)}` : "") + (c ? ` + repaso $${c.toFixed(4)}${s.recheck.model ? " " + esc(s.recheck.model) : ""}` : ""));
}
function go(i) { idx = Math.max(0, Math.min(S.length - 1, i)); page = 0; render(); }
function setStatus(v, advance) {
  const s = S[idx]; state[s.id] = {...st(s), status: v, note: $("note").value}; save();
  if (advance && idx < S.length - 1) go(idx + 1); else render(); fillJump();
}
function updRev() { $("revcount").textContent = S.filter(x => st(x).checked).length + " / " + S.length + " revisadas"; }
$("reviewed").onchange = e => { const s = S[idx]; state[s.id] = {...st(s), checked: e.target.checked}; save(); fillJump(); updRev(); };
function fillJump() {
  $("jump").innerHTML = S.map((s, i) => `<option value="${i}">${i + 1}. ${esc(s.id)}${s.tag ? " · " + esc(s.tag) : ""} ${st(s).checked ? "☑" : "☐"} ${({ok:"✓",flag:"⚑"})[st(s).status] || ""}</option>`).join("");
  $("jump").value = idx;
}
$("prev").onclick = () => go(idx - 1); $("next").onclick = () => go(idx + 1);
$("jump").onchange = e => go(+e.target.value);
$("markok").onclick = () => setStatus("ok", true);
$("markflag").onclick = () => { setStatus("flag", false); $("note").focus(); };
$("clear").onclick = () => { delete state[S[idx].id]; save(); fillJump(); render(); };
$("note").oninput = () => { const s = S[idx]; state[s.id] = {...st(s), note: $("note").value}; save(); };
$("scan").addEventListener("scroll", () => { if (syncTick) return; syncTick = true; requestAnimationFrame(() => { syncTick = false; syncAnswers(); }); });
$("scan").onclick = e => { if (e.target.tagName === "IMG") $("scan").classList.toggle("zoom"); };
$("export").onclick = () => {
  const q = v => '"' + String(v ?? "").replace(/"/g, '""') + '"';
  const lines = ["folio,archivo,revisada,estado,nota"].concat(S.map(s => [q(s.id), q(s.file), q(st(s).checked ? "sí" : "no"), q(({ok:"correcta",flag:"con error"})[st(s).status] || "sin revisar"), q(st(s).note)].join(",")));
  $("csv").value = lines.join("\n"); $("exportcard").hidden = false; $("copied").textContent = "";
  $("exportcard").scrollIntoView({behavior: "smooth", block: "nearest"});
};
$("closeexp").onclick = () => { $("exportcard").hidden = true; };
$("copy").onclick = async () => {
  const t = $("csv"); t.select();
  try { await navigator.clipboard.writeText(t.value); $("copied").textContent = "Copiado"; }
  catch (e) { $("copied").textContent = "Selecciona el texto y copia con Ctrl/Cmd+C"; }
};
document.addEventListener("keydown", e => {
  if (e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
  if (e.key === "ArrowRight") go(idx + 1); else if (e.key === "ArrowLeft") go(idx - 1);
  else if (e.key.toLowerCase() === "o") setStatus("ok", true); else if (e.key.toLowerCase() === "f") { setStatus("flag", false); $("note").focus(); e.preventDefault(); }
});
fillJump(); render();
</script>
"""

LOCAL_WRAP = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{head}</head>
<body>
{body}</body>
</html>
"""


def sheet_info(pdf, meta, responses, listing, before_dir):
    """Per-survey info for --list mode: what the reviewers' sheet says, what the fix should show, and before/after."""
    sys.path.insert(0, str(REPO / "scripts" / "extraction"))
    from page_rules import load_error_codes, ERROR_LABELS, missing_ranges
    row = load_error_codes().get(pdf.stem) or {}
    code = (row.get("codigo") or "").lower()
    in_a, in_b = pdf.stem in listing.get("A", []), pdf.stem in listing.get("B", [])
    why = []
    if in_b:
        why.append("figura en la hoja de errores y se había extraído antes de las reglas nuevas")
    if in_a:
        why.append("el encabezado impreso es de 50 preguntas pero se había extraído como de 68 (regla antigua por carpeta)")
    tq, gr = meta.get("total_questions"), meta.get("form_grade_range") or meta.get("grade_range")
    expect = [f"Formulario de {tq} preguntas ({gr}); «Datos extraídos» debe mostrar el mismo rango y tipo ({meta.get('type')}) que el encabezado impreso en la pág. 1."]
    skipped = meta.get("pages_skipped") or []
    if code in ("3a", "3b"):
        expect.append("Páginas omitidas: " + (", ".join(f"pág. {x['page']}" for x in skipped) or "ninguna") +
                      " (portada repetida y hoja de consentimiento; deben verse atenuadas a la izquierda).")
        expect.append(f"Nombre, RUN, folio, fecha y edad leídos de la portada que se conserva (código {code}: pág. {1 if code == '3a' else 2}).")
        expect.append(f"Las {tq} preguntas deben salir de las hojas de preguntas, con las escalas en el orden del tipo {meta.get('type')}.")
    if code == "2":
        expect.append("Sobran hojas de respuesta: las respuestas deben venir de la copia que indica la observación; revisar que no se mezclen copias.")
    if code == "1":
        rg = missing_ranges(" — ".join(x for x in (row.get("comentario"), row.get("observacion_focus")) if x))
        if rg:
            expect.append("Preguntas " + ", ".join(f"{r.start}–{r.stop - 1}" for r in rg) + " deben quedar sin respuesta con la nota «Hoja faltante (código 1)».")
        expect.append("Las demás preguntas deben coincidir con lo marcado en las hojas que sí vienen en el PDF (comprobar el número de pregunta impreso).")
    if in_a and not code:
        expect.append("Debe quedar de 50 preguntas con 50 respuestas (antes: 68 preguntas con solo 50 respuestas y escalas mal asignadas desde la P32).")
    before = {}
    bp = (before_dir / f"{pdf.stem}.json") if before_dir else None
    changes = []
    if bp and bp.exists():
        old = json.loads(bp.read_text(encoding="utf-8"))
        om = old["metadata"]
        before = {"total_questions": om.get("total_questions"), "grade_range": om.get("form_grade_range") or om.get("grade_range"),
                  "type": om.get("type"), "form_header": om.get("form_header"),
                  "nulls": sum(1 for r in old["responses"] if r.get("answer") is None)}
        oa = {str(r["question"]): r.get("answer") for r in old["responses"]}
        changes = [{"q": r["question"], "old": oa.get(str(r["question"])), "new": r.get("answer")}
                   for r in responses if str(r["question"]) in oa and oa[str(r["question"])] != r.get("answer")]
        if before["total_questions"] != tq:
            expect.append(f"Cuidado: la numeración cambió ({before['total_questions']} → {tq} preguntas), así que la lista de respuestas cambiadas no es comparable pregunta a pregunta.")
    label = ERROR_LABELS.get(code) or ("sin código: formulario mal asignado" if in_a else "")
    return {"where": f"{pdf.parent.parent.name} {pdf.parent.name}", "tag": code or "forma", "before": before, "changes": changes,
            "sheet": {"code": code, "label": label, "comentario": row.get("comentario") or "", "observacion": row.get("observacion_focus") or "",
                      "reason": "; ".join(why), "expect": expect}}


def folio_key(name):
    m = re.search(r"(\d+)$", name)
    return (int(m.group(1)) if m else 0, name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?", type=Path, default=DEFAULT_FOLDER)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--dpi", type=int, default=110)
    ap.add_argument("--list", type=Path, help="JSON file {\"pdfs\": [...], \"A\": [...], \"B\": [...]}: review these PDFs (any folder) "
                                              "with the reviewers' sheet info and a before/after comparison")
    ap.add_argument("--before", type=Path, help="Folder with the JSONs from before the re-extraction (for --list)")
    ap.add_argument("--title", default=None)
    args = ap.parse_args()

    folder = args.folder.resolve()
    out = (args.out or REPO / "2026-09" / "review" / (args.title or folder.name).replace("/", "-")).resolve()
    img_dir = out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)

    listing = json.loads(args.list.read_text(encoding="utf-8")) if args.list else None
    if listing:
        jsons = sorted((Path(x).with_suffix(".json") for x in listing["pdfs"]), key=lambda p: (p.parent.name, folio_key(p.stem)))
    else:
        jsons = sorted(folder.glob("*.json"), key=lambda p: folio_key(p.stem))
    surveys = []
    for jp in jsons:
        pdf = jp.with_suffix(".pdf")
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
            meta, responses = data["metadata"], data["responses"]
        except Exception:
            continue
        if not pdf.exists():
            continue
        pages = []
        images = pdf2image.convert_from_path(str(pdf), dpi=args.dpi)
        for i, im in enumerate(images, 1):
            rel = f"img/{pdf.stem}_p{i}.jpg"
            im.convert("RGB").save(out / rel, "JPEG", quality=72, optimize=True)
            pages.append(rel)
        wide = len(responses) > 50  # 6°-7° and 7°-8° forms have 68 questions
        sv = {"id": pdf.stem, "file": pdf.name, "meta": meta, "responses": responses, "pages": pages,
              "scale1_end": 49 if wide else 31,
              "usage": data.get("extraction_usage"), "reusage": data.get("reextraction_usage"), "recheck": data.get("recheck_usage")}
        if listing:
            sv.update(sheet_info(pdf, meta, responses, listing, args.before))
        surveys.append(sv)
        print(f"  {pdf.name}: {len(pages)} pages, {len(responses)} answers")

    if not surveys:
        sys.exit(f"No surveys (json+pdf pairs) found in {folder}")
    payload = {"folder": args.title or f"{folder.parent.name} / {folder.name}", "surveys": surveys}
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    body = BODY.replace("__DATA__", blob)
    # index.html: standalone local page. artifact.html: the Artifact-contract form (no document wrapper).
    (out / "index.html").write_text(LOCAL_WRAP.format(head=HEAD, body=body), encoding="utf-8")
    (out / "artifact.html").write_text(HEAD + body, encoding="utf-8")
    print(f"\n{len(surveys)} surveys -> {out / 'index.html'} (+ artifact.html)")


if __name__ == "__main__":
    main()
