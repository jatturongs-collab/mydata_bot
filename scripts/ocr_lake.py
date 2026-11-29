r"""ocr_lake.py - give every lake PDF / image that has no .txt twin one, so it can be read.

    python -X utf8 scripts\ocr_lake.py                 # dry run, whole lake: what would get a .txt (writes nothing)
    python -X utf8 scripts\ocr_lake.py RJH,VIH --apply # create the missing .txt twins (+ broker cards) for these stocks
    python -X utf8 scripts\ocr_lake.py --apply --kinds pdf-scan,image

Kinds (a file is listed only when <stem>.txt does not exist; folders starting with '_' are skipped):
  pdf-text   PDF with a text layer -> text from the PDF (no OCR needed)
  pdf-scan   PDF without a text layer (image-only scan) -> OCR every page (Tesseract tha+eng, 300 dpi, max 40 pages)
  image      .jpg .jpeg .png .webp .tif .tiff .bmp -> OCR
Writes (create-only, never replaces): <stem>.txt with '<!-- page N -->' markers and a first-line note saying where the
text came from ("OCR: check numbers against the original"). A broker paper the broker DB marked 'scan' also gets
its .card.md and its DB row (status ok, text_from ocr, page text for search); broker_research.md is re-exported.
Then INDEX.csv / MANIFEST.md are refreshed for the stocks touched. Tesseract (with the 'tha' language) is installed
by the owner (Windows build, or inside WSL: then it runs as `wsl.exe -e tesseract`, image on stdin); without it the
OCR kinds are listed as 'needs tesseract' and skipped.
"""
import argparse, hashlib, os, re, shutil, subprocess, sys, tempfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                  # noqa: E402

IMG = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
KINDS = ("pdf-text", "pdf-scan", "image")
OCR_KINDS = {"pdf-scan", "image"}
MIN_TEXT = 100            # characters in the whole PDF below which it counts as a scan
MAX_OCR_PAGES = 40
DPI = 300
WIN_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
NOTE = {"pdf-text": "<!-- text from the PDF text layer ({name}), made by ocr_lake.py {day} -->",
        "pdf-scan": "<!-- OCR text of a scanned PDF ({name}): Tesseract {langs}, {day}. OCR can misread Thai and "
                    "numbers: check figures against the original -->",
        "image": "<!-- OCR text of an image ({name}): Tesseract {langs}, {day}. Charts give only their labels; OCR can "
                 "misread Thai and numbers: check figures against the original -->"}


# ---------------------------------------------------------------- tesseract
def tesseract_cmd():
    """Command (list) that runs Tesseract: Windows tesseract.exe on PATH or in Program Files, else the one inside
    WSL (wsl.exe -e tesseract) when WSL has it. None when there is none."""
    p = shutil.which("tesseract")
    if p:
        return [p]
    if WIN_TESSERACT.is_file():
        return [str(WIN_TESSERACT)]
    wsl = shutil.which("wsl.exe") or shutil.which("wsl")
    if wsl:
        try:
            r = subprocess.run([wsl, "-e", "sh", "-c", "command -v tesseract"], capture_output=True, text=True,
                               timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return [wsl, "-e", "tesseract"]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def ocr_langs(cmd):
    """'tha+eng' when both are installed, 'eng' when only English, None when tesseract does not answer."""
    try:
        r = subprocess.run([*cmd, "--list-langs"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    have = set((r.stdout + r.stderr).decode("utf-8", "replace").split())
    if "tha" in have and "eng" in have:
        return "tha+eng"
    return "eng" if "eng" in have else None


def ocr_status():
    """(cmd, langs, message). cmd None = OCR not possible."""
    cmd = tesseract_cmd()
    if not cmd:
        return None, None, "Tesseract not found (PATH, C:\\Program Files\\Tesseract-OCR, or WSL)"
    where = "WSL" if "-e" in cmd else cmd[0]
    langs = ocr_langs(cmd)
    if not langs:
        return None, None, f"Tesseract ({where}) lists no usable language"
    note = "" if langs == "tha+eng" else " - Thai ('tha') is not installed, so Thai text will be lost"
    return cmd, langs, f"Tesseract {where} ({langs}){note}"


def _ocr_png(cmd, langs, png):
    """OCR one image file. The image goes in on stdin, so the same call works for Windows and WSL Tesseract."""
    r = subprocess.run([*cmd, "stdin", "stdout", "-l", langs, "--psm", "4"], input=Path(png).read_bytes(),
                       capture_output=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"tesseract rc={r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return r.stdout.decode("utf-8", "replace")


def ocr_pdf(path, cmd, langs):
    import pymupdf
    out = []
    with tempfile.TemporaryDirectory() as tmp, pymupdf.open(path) as doc:
        for i, page in enumerate(doc):
            if i >= MAX_OCR_PAGES:
                break
            png = Path(tmp) / f"p{i}.png"
            page.get_pixmap(dpi=DPI).save(str(png))
            out.append(_ocr_png(cmd, langs, png))
    return out


def ocr_image(path, cmd, langs):
    return [_ocr_png(cmd, langs, path)]


def pdf_pages(path):
    import pymupdf
    with pymupdf.open(path) as d:
        return [p.get_text() for p in d]


# ---------------------------------------------------------------- what needs a twin
def kind_of(path):
    s = path.suffix.lower()
    if s in IMG:
        return "image"
    if s != ".pdf":
        return None
    try:
        n = sum(len(p.strip()) for p in pdf_pages(path))
    except Exception:
        return None                      # unreadable PDF: do not guess
    return "pdf-text" if n >= MIN_TEXT else "pdf-scan"


LAYERS = ("filings", "transcripts", "references")     # the only stock folders this bot may write in (AGENTS.md)


def roots(tickers=None, market="TH"):
    """Folders to scan: <T>\\{filings,transcripts,references} per stock; the whole lake adds etc\\sectors\\."""
    base = common.LAKE / market
    stocks = tickers or (sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else [])
    out = [base / t / L for t in stocks for L in LAYERS if (base / t / L).is_dir()]
    sec = common.SECTORS_DIR
    return out + ([sec] if sec.is_dir() and not tickers else [])


def targets(tickers=None, kinds=KINDS, market="TH"):
    """[(path, kind)] of lake files with no .txt twin."""
    out = []
    for r in roots(tickers, market):
        for f in sorted(r.rglob("*")):
            if not f.is_file() or f.with_suffix(".txt").exists():
                continue
            if any(p.startswith("_") for p in f.relative_to(r).parts[:-1]):
                continue
            k = kind_of(f) if (f.suffix.lower() in IMG or f.suffix.lower() == ".pdf") else None
            if k in kinds:
                out.append((f, k))
    return out


def twin_text(pages, note):
    return note + "\n" + "\n".join(f"<!-- page {i} -->\n{p.strip()}\n" for i, p in enumerate(pages, 1))


def owner_of(path, market="TH"):
    """Ticker for a lake file under TH\\<T>\\, else None (sectors)."""
    try:
        rel = path.relative_to(common.LAKE / market)
        return rel.parts[0]
    except ValueError:
        return None


# ---------------------------------------------------------------- broker DB rows marked 'scan'
def _set_pages(conn, paper_id, pages):
    """Replace a paper's page text, keeping the FTS index in step (it has an insert trigger only)."""
    fts = conn.execute("SELECT 1 FROM sqlite_master WHERE name='paper_pages_fts'").fetchone()
    for row in conn.execute("SELECT rowid, text FROM paper_pages WHERE paper_id=?", (paper_id,)).fetchall():
        if fts:
            conn.execute("INSERT INTO paper_pages_fts(paper_pages_fts, rowid, text) VALUES ('delete', ?, ?)",
                         (row[0], row[1]))
        conn.execute("DELETE FROM paper_pages WHERE rowid=?", (row[0],))
    for i, t in enumerate(pages, 1):
        conn.execute("INSERT INTO paper_pages(paper_id, page_no, text) VALUES (?, ?, ?)", (paper_id, i, t))


def update_broker(path, pages, how, log=print):
    """If the broker DB holds this PDF as 'scan': card + DB row from the new text. Returns True when updated."""
    import broker_card as C
    import broker_db as brdb
    rel = path.relative_to(common.LAKE).as_posix()
    conn = brdb.connect()
    try:
        rows = conn.execute("SELECT p.*, pt.ticker FROM research_papers p LEFT JOIN paper_tickers pt "
                            "ON pt.paper_id=p.paper_id WHERE p.rel_path=? AND p.status='scan'", (rel,)).fetchall()
        if not rows:
            return False
        import fetch_broker as FB
        clean = [C.clean(p) for p in pages]
        full = "\n".join(clean)
        card = C.card_text(clean)
        sig = hashlib.md5(re.sub(r"\s+", "", full).encode("utf-8")).hexdigest()
        base = path.name[: -len(".pdf")]
        for p in rows:
            meta = C.meta(path.name, full, None)
            kind = (p["report_type"] or meta.get("kind") or "paper") + (" · text by OCR" if how == "ocr" else "")
            FB.write_card(path.parent, base, {
                "date": p["publish_date"] or "undated", "date_from": p["date_source"], "broker": p["broker"] or "?",
                "kind": kind, "ticker": p["ticker"] or p["folder_label"], "title": p["title"] or meta.get("title") or base,
                "card": card})
            with conn:
                conn.execute("UPDATE research_papers SET status='ok', text_from=?, text_sig=?, n_chars=?, card_text=?, "
                             "lang=?, extract_version=?, updated_at=datetime('now','localtime') WHERE paper_id=?",
                             (how, sig, len(full.strip()), card, C.detect_lang(full), C.CARD_VERSION, p["paper_id"]))
                _set_pages(conn, p["paper_id"], clean)
        log(f"    card + broker DB updated ({len(rows)} row(s))")
        return True
    finally:
        conn.close()


# ---------------------------------------------------------------- run
def make_twin(path, kind, cmd=None, langs=None, log=print):
    """Create <stem>.txt (create-only). Returns (status, n_chars): new | empty | exists."""
    twin = path.with_suffix(".txt")
    if twin.exists():
        return "exists", 0
    if kind == "pdf-text":
        pages, how = pdf_pages(path), "pdf"
    elif kind == "pdf-scan":
        pages, how = ocr_pdf(path, cmd, langs), "ocr"
    else:
        pages, how = ocr_image(path, cmd, langs), "ocr"
    if sum(len(p.strip()) for p in pages) < 20:
        return "empty", 0
    if path.suffix.lower() == ".pdf" and "references" in path.parts:
        import broker_card as C
        pages = [C.clean(p) for p in pages]
    note = NOTE[kind].format(name=path.name, langs=langs or "-", day=date.today().isoformat())
    with open(twin, "xb") as f:                  # create-only
        f.write(twin_text(pages, note).encode("utf-8"))
    if path.suffix.lower() == ".pdf":
        update_broker(path, pages, how, log=log)
    return "new", sum(len(p.strip()) for p in pages)


def twin_for(path, kinds=KINDS, log=print):
    """Give ONE lake file its .txt twin right after intake (add_item, fetch_set). Never raises.
    kinds limits the work (fetch_set passes pdf-text only: OCR of a long scan belongs to ocr_lake / --ocr).
    Returns new | exists | empty | not needed | skipped (<kind>) | needs tesseract | failed: <reason>."""
    path = Path(path)
    if path.with_suffix(".txt").exists():
        return "exists"
    k = kind_of(path) if path.suffix.lower() in IMG | {".pdf"} else None
    if k is None:
        return "not needed"
    if k not in kinds:
        return f"skipped ({k})"
    cmd, langs = None, None
    if k in OCR_KINDS:
        cmd, langs, _msg = ocr_status()
        if not cmd:
            return "needs tesseract"
    try:
        st, _n = make_twin(path, k, cmd, langs, log=log)
    except Exception as e:
        return f"failed: {e}"
    return st


def main(argv=None):
    ap = argparse.ArgumentParser(description="Create missing .txt twins for lake PDFs and images (OCR when needed)")
    ap.add_argument("tickers", nargs="?", help="VIH or VIH,RJH (default: the whole lake incl. sectors)")
    ap.add_argument("--kinds", default=",".join(KINDS), help="comma list of " + ",".join(KINDS))
    ap.add_argument("--apply", action="store_true", help="write the .txt files (default: dry run)")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args(argv)
    tickers = [t.strip().upper() for t in (a.tickers or "").replace(" ", ",").split(",") if t.strip()]
    kinds = tuple(k for k in KINDS if k in {x.strip() for x in a.kinds.split(",")})
    if not kinds:
        ap.error(f"--kinds must name at least one of {', '.join(KINDS)}")
    cmd, langs, msg = ocr_status()
    found = targets(tickers or None, kinds)
    print(f"== ocr_lake | {'APPLY' if a.apply else 'DRY RUN'} | {', '.join(tickers) or 'whole lake'} | "
          f"kinds {','.join(kinds)} | {len(found)} file(s) without a .txt", flush=True)
    print(f"[ocr] {msg}", flush=True)
    counts = {}
    for k in kinds:
        counts[k] = sum(1 for _, kk in found if kk == k)
    print("[plan] " + " · ".join(f"{k} {n}" for k, n in counts.items()), flush=True)

    from receipt import Receipt
    touched, failed, results = set(), [], {"new": 0, "empty": 0, "skipped": 0, "failed": 0}
    with Receipt("ocr_lake", target=",".join(tickers) or "lake", actor=a.actor) as r:
        for i, (f, k) in enumerate(found, start=1):
            rel = f.relative_to(common.LAKE).as_posix()
            if k in OCR_KINDS and not cmd:
                print(f"  [{i}/{len(found)}] {k:<8} {rel}  -> needs tesseract (skipped)", flush=True)
                results["skipped"] += 1
                continue
            if not a.apply:
                print(f"  [{i}/{len(found)}] {k:<8} {rel}  -> would create {f.with_suffix('.txt').name}", flush=True)
                continue
            r.fetched()
            try:
                st, n = make_twin(f, k, cmd, langs)
            except Exception as e:
                print(f"  [{i}/{len(found)}] {k:<8} {rel}  ❌ {e}", flush=True)
                results["failed"] += 1
                failed.append(rel)
                r.fail(f"{f.name}: {e}")
                continue
            if st == "new":
                results["new"] += 1
                r.new()
                r.verify_file(f.with_suffix(".txt"))
                t = owner_of(f)
                if t:
                    touched.add(t)
                print(f"  [{i}/{len(found)}] {k:<8} {rel}  ✅ .txt ({n:,} chars)", flush=True)
            else:
                results["empty"] += 1
                print(f"  [{i}/{len(found)}] {k:<8} {rel}  ⚠️ no text found (nothing written)", flush=True)
    if a.apply and touched:
        try:
            import broker_db as brdb
            import fetch_broker as FB
            conn = brdb.connect()
            FB.export(conn, sorted(touched), actor=a.actor, log=lambda m: print(m, flush=True))
            conn.close()
        except Exception as e:
            print(f"[export] broker_research.md not refreshed: {e}", flush=True)
        import rebuild_index
        rebuild_index.refresh(sorted(touched), log=lambda m: print(m, flush=True))
    print(f"[done] new {results['new']} · no text {results['empty']} · needs tesseract {results['skipped']} · "
          f"failed {results['failed']}", flush=True)
    if a.apply:
        common.audit(",".join(sorted(touched))[:200] or ",".join(tickers) or "lake", "ocr_lake", files=results["new"],
                     status="SUCCESS" if not results["failed"] else f"WARNING {results['failed']} failed", actor=a.actor)
    return 1 if results["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
