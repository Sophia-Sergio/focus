#!/usr/bin/env python3
"""Idempotent sync of PDFs from box.itservicios.cl into a local folder,
preserving the server folder tree.

Usage: sync_itservicios.py [OUT_DIR] [--only NAME_OR_PATH ...] [--folder PATH ...]
       (OUT_DIR default: <repo>/2026-09/pdfs)
  --folder  check/download every file under a server folder
          (BIOBÍO/Liceo La Asunción/5A). Can be combined with --only.
  --only  check/download just these files instead of the whole tree. Each value is
          a file name (47625A1 or 47625A1.pdf) or a server path ending in it
          (BIOBÍO/Liceo La Asunción/5A/47625A1.pdf). Skips hashing everything else.
Reads IT_SERVICIOS_KEY from the environment or <repo>/.env.

Safe to run repeatedly: files already present with a matching SHA-256 are
skipped; downloads go to a .part file, are SHA-256 verified, then renamed.
Also writes <OUT_DIR>/.comentarios.json (comment text + date per file).
Never deletes anything. Exit code 1 if any file failed.
"""
import hashlib, http.client, json, os, ssl, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = "https://box.itservicios.cl/api/v1"
REPO = Path(__file__).resolve().parents[3]
WORKERS = 4  # parallel downloads; request starts are still paced to <120/min


def load_key():
    key = os.environ.get("IT_SERVICIOS_KEY")
    env = REPO / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line.startswith("IT_SERVICIOS_KEY="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    if not key:
        sys.exit("IT_SERVICIOS_KEY not found in environment or .env")
    return key


def ssl_context():
    # python.org builds on macOS often lack CA certs; fall back to system bundle.
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and os.path.exists("/etc/ssl/cert.pem"):
        ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    return ctx


KEY = load_key()
CTX = ssl_context()


def req(url, tries=4):
    for i in range(tries):
        try:
            r = urllib.request.Request(url, headers={"Authorization": "Bearer " + KEY})
            return urllib.request.urlopen(r, timeout=120, context=CTX)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or i == tries - 1:
                raise
            time.sleep(5 * (i + 1))
        except (urllib.error.URLError, TimeoutError):
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def list_files():
    files, page = [], 1
    while True:
        for i in range(6):
            try:
                with req(f"{BASE}/archivos?tipo=pdf&por_pagina=100&pagina={page}") as r:
                    d = json.load(r)
                break
            except (http.client.HTTPException, json.JSONDecodeError, ConnectionError, TimeoutError):
                if i == 5:
                    raise
                time.sleep(5 * (i + 1))
        files += d["archivos"]
        if not d["archivos"] or len(files) >= d["total"]:
            return files
        page += 1


def safe(s):
    return s.strip().replace("/", "_")


def load_renames(out):
    """Ledger written by scripts/extraction/rename_by_folio.py: original path -> renamed file."""
    import unicodedata
    f = out / ".renames.json"
    if not f.exists():
        return {}
    return {unicodedata.normalize("NFC", k): v for k, v in json.loads(f.read_text(encoding="utf-8")).items()}


def main():
    args = sys.argv[1:]
    only, folders, cur = [], [], None
    rest = []
    for x in args:
        if x == "--only":
            cur = only
        elif x == "--folder":
            cur = folders
        elif cur is not None and not x.startswith("-"):
            cur.append(x)
        else:
            rest.append(x)
            cur = None
    args = rest
    if ("--only" in sys.argv and not only) or ("--folder" in sys.argv and not folders):
        sys.exit(__doc__)
    if args and args[0].startswith("-"):
        sys.exit(__doc__)
    out = Path(args[0]) if args else REPO / "2026-09" / "pdfs"
    files = list_files()
    renames = load_renames(out)
    # Comments left by itservicios on each file (API fields comentario / comentario_fecha).
    # Rewritten on every run from the live listing, keyed by the server path.
    comments = {
        "/".join([safe(x) for x in a["ruta_carpeta"].split(" / ")] + [safe(a["nombre"])]): {
            "id": a["id"], "comentario": a["comentario"], "comentario_fecha": a.get("comentario_fecha"),
            "sha256": a["sha256"], "paginas": a.get("paginas")}
        for a in files if a.get("comentario")}
    if only or folders:
        import unicodedata
        nfc = lambda t: unicodedata.normalize("NFC", t).strip("/")
        want = [nfc(o) for o in only]
        want = [w if w.lower().endswith(".pdf") else w + ".pdf" for w in want]
        fol = [nfc(f) for f in folders]

        def key(a):
            return nfc("/".join([safe(x) for x in a["ruta_carpeta"].split(" / ")] + [safe(a["nombre"])]))

        sel = [a for a in files if any(key(a) == w or key(a).endswith("/" + w) for w in want)
               or any(key(a).startswith(f + "/") for f in fol)]
        if not sel:
            sys.exit(f"--only/--folder: no file on the server matches {only + folders}")
        print(f"selected {len(sel)} of {len(files)} server files", flush=True)
        files = sel
    out.mkdir(parents=True, exist_ok=True)
    (out / ".comentarios.json").write_text(json.dumps(comments, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"comments saved: {len(comments)} -> {out / '.comentarios.json'}")
    ok = skip = bad = 0
    todo = []
    for a in files:
        d = out.joinpath(*[safe(s) for s in a["ruta_carpeta"].split(" / ")])
        d.mkdir(parents=True, exist_ok=True)
        dest = d / safe(a["nombre"])
        import unicodedata
        r = renames.get(unicodedata.normalize("NFC", str(dest.relative_to(out))))
        if r and r["sha256"] == a["sha256"] and (out / r["renamed_to"]).exists():
            skip += 1  # renamed to its folio locally; do not re-download the original name
            continue
        if dest.exists() and sha256(dest) == a["sha256"]:
            skip += 1
            continue
        todo.append((a, dest))

    gate, last = threading.Lock(), [0.0]

    def pace():  # global limit: one request start every 0.6 s (<120 req/min) across all workers
        with gate:
            wait = last[0] + 0.6 - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            last[0] = time.monotonic()

    def fetch(a, dest):
        tmp = dest.with_name(dest.name + ".part")
        try:
            pace()
            with req(a["descargar"]) as r, open(tmp, "wb") as f:
                while c := r.read(1 << 20):
                    f.write(c)
            if sha256(tmp) != a["sha256"]:
                raise RuntimeError("sha256 mismatch")
            os.replace(tmp, dest)  # also replaces a changed file of same name
            print("downloaded", dest.relative_to(out), flush=True)
            return True
        except Exception as e:
            tmp.unlink(missing_ok=True)
            print(f"FAIL id={a['id']} {a['nombre']}: {e}", file=sys.stderr, flush=True)
            return False

    print(f"to download: {len(todo)} (skipped {skip}), {WORKERS} workers", flush=True)
    with ThreadPoolExecutor(WORKERS) as ex:
        for res in ex.map(lambda t: fetch(*t), todo):
            ok += res
            bad += not res
    print(f"{time.strftime('%F %T')} listed={len(files)} downloaded={ok} skipped={skip} failed={bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
