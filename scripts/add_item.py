"""Intake: add an outside-opinion item (note, paper, interview, video, web page, guru post ...) to a stock's folder.

Examples
  python -X utf8 add_item.py --ticker CPALL --type PAPER --source KS --file D:\\dl\\ks_cpall.pdf --why "target price logic"
  python -X utf8 add_item.py --ticker CPALL,CPAXT --type GURU1 --source "Guru1 FB" --url https://facebook.com/... --text "pasted post text" --why "view on retail"
  python -X utf8 add_item.py --ticker CPALL --type VIDEO --url https://www.youtube.com/watch?v=XXXX --why "CEO interview" --management
  python -X utf8 add_item.py --ticker CPALL --type WEB --url https://... --why "company IR page"
  python -X utf8 add_item.py --ticker RJH --type GURU --guru pop --file D:\\dl\\snip.png --why "Q3 margin view"
  python -X utf8 add_item.py --ticker RJH --type MYSELF --text "IPD 62% in Q3 per IR call" --why "check vs Oppday"
Add --dry-run to see what would happen. Nothing is overwritten; duplicates (same URL / video id / file hash) are refused.

Own notes: --type MYSELF -> references\\myself\\ (card tier own-view; never packed for NotebookLM).
A PDF or picture gets its .txt twin right away (ocr_lake; OCR needs Tesseract).
"""
import argparse, hashlib, html, re, subprocess, sys, tempfile, json
from datetime import date, datetime
from pathlib import Path
import naming, registry
from common import LAKE, audit, ticker_dir
from receipt import Receipt

ALLOWED = {"INTERVIEW", "VIDEO", "PAPER", "WEB", "SOCIAL", "GURU1", "GURU2", "BROKER", "NEWS", "THAIVI", "PR",
           # added 2026-11-20 (owner): own notes, company visit, ThaiVI deep dive, named guru, company IR / AGM material
           "MYSELF", "CV", "THAIVI-deepdive", "GURU", "IR", "AGM"}
MANAGEMENT_TYPES = {"CV", "IR", "AGM"}         # the company speaks: card tier management-claims
GURU_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,29}$")
UA = "MyData-research-bot/1.0 (personal stock research; polite, rate-limited)"


def is_youtube(u):
    return bool(re.search(r"(youtube\.com|youtu\.be)", u or ""))


def yt_id(u):
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", u)
    return m.group(1) if m else None


def fetch_youtube(url):
    """Return (text, meta). Subtitles only, ONE track: the video's original language, else th, else en
    (manual beats auto for the same language); no video download.
    meta also carries segments [(start_seconds, text)], language, uploader_id, duration (used by media\\ytsum)."""
    base = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--skip-download"]
    j = subprocess.run(base + ["--dump-json", url], capture_output=True, text=True, encoding="utf-8", timeout=120)
    if j.returncode != 0:
        err = [ln for ln in j.stderr.splitlines() if ln.startswith("ERROR")]
        msg = (err[-1] if err else j.stderr.strip()[-200:])
        msg = re.sub(r"^ERROR:\s*(\[youtube\]\s*)?", "", msg).split(" Use --cookies")[0]   # keep the reason, drop the cookie help text
        raise RuntimeError("yt-dlp could not read the video: " + msg[:300])
    meta = json.loads(j.stdout)
    cands = sub_candidates(meta)
    if not cands:
        raise RuntimeError("no subtitles available for this video")
    raw, errors = None, []
    for key, is_auto in cands[:4]:          # next track if one is refused (e.g. HTTP 429 on a translated track)
        with tempfile.TemporaryDirectory() as td:
            p = subprocess.run(base + ["--write-auto-subs" if is_auto else "--write-subs", "--sub-langs", key,
                                       "--sub-format", "vtt", "-o", str(Path(td) / "v.%(ext)s"), url],
                               capture_output=True, text=True, encoding="utf-8", timeout=180)
            vtts = sorted(Path(td).glob("*.vtt"))
            if vtts:
                raw = vtts[0].read_text(encoding="utf-8", errors="replace")
                break
            err = [ln for ln in p.stderr.splitlines() if ln.startswith("ERROR")]
            errors.append(f"{key}: {(err[-1] if err else p.stderr.strip()[-150:])[:200]}")
    if raw is None:
        raise RuntimeError("subtitles exist but could not be downloaded - " + " | ".join(errors))
    segs = vtt_segments(raw)
    d = meta.get("upload_date") or ""
    return "\n".join(t for _, t in segs), {
        "title": meta.get("title", ""), "channel": meta.get("uploader", ""),
        "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else None, "id": meta.get("id"),
        "sub_lang": key, "sub_auto": is_auto, "language": meta.get("language"),
        "uploader_id": meta.get("uploader_id"), "duration": meta.get("duration"), "segments": segs}


def pick_sub_lang(meta):
    """First choice of sub_candidates() -> (key, is_auto) or (None, None)."""
    c = sub_candidates(meta)
    return c[0] if c else (None, None)


def sub_candidates(meta):
    """Ordered subtitle tracks [(key, is_auto)]: original language (meta 'language', else the auto '<x>-orig'
    track), then th, then en. Per language: manual first, then auto '-orig', then auto (machine translation).
    A regional code also matches its base language and variants: 'en-US' -> en-US, en, en-GB ..."""
    manual = [k for k in (meta.get("subtitles") or {}) if k != "live_chat"]
    auto = list(meta.get("automatic_captions") or {})
    orig = meta.get("language") or next((k[:-5] for k in auto if k.endswith("-orig")), None)
    out = []

    def add(key, is_auto):
        if (key, is_auto) not in out:
            out.append((key, is_auto))

    for lang in [x for x in (orig, "th", "en") if x]:
        base = lang.split("-")[0].lower()
        names = list(dict.fromkeys([lang, base]))
        for k in names + [m for m in manual if m.lower().startswith(base + "-")]:
            if k in manual:
                add(k, False)
        for k in [n + "-orig" for n in names] + names:
            if k in auto:
                add(k, True)
    return out


def _vtt_secs(t):
    h, m, s = (["0"] + t.split(":"))[-3:]
    return int(h) * 3600 + int(m) * 60 + float(s)


def vtt_segments(raw):
    """VTT -> [(start_seconds, text)]; tags stripped, rolling duplicate lines of auto captions dropped."""
    segs, last, start, buf, in_cue = [], "", None, [], False

    def flush():
        nonlocal last
        for ln in buf:
            if ln != last:
                segs.append((int(start), ln))
                last = ln

    for ln in raw.splitlines():
        if "-->" in ln:
            if start is not None:
                flush()
            buf, start, in_cue = [], _vtt_secs(ln.split("-->")[0].strip()), True
            continue
        ln = html.unescape(re.sub(r"<[^>]+>", "", ln)).strip()
        if not ln:                    # blank line ends a cue; header / cue ids sit outside cues
            in_cue = False
            continue
        if in_cue:
            buf.append(ln)
    if start is not None:
        flush()
    return segs


def fetch_web(url):
    import requests
    from bs4 import BeautifulSoup
    r = requests.get(url, headers={"User-Agent": UA}, timeout=45)
    if r.status_code != 200:
        raise RuntimeError(f"page refused: HTTP {r.status_code} (not working around it; save the page yourself and use --file)")
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "nav", "footer", "noscript"]):
        t.decompose()
    title = (soup.title.string or "").strip() if soup.title else ""
    text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n")).strip()
    return text, {"title": title}


def slugify(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-")[:40] or "item"


def tier_of(a):
    if a.type == "MYSELF":
        return "own-view"
    return "management-claims" if a.management or a.type in MANAGEMENT_TYPES else "opinion"


def card(path_name, a, tickers, sha, meta):
    return "\n".join([
        "---", f"file: {path_name}", f"type: {a.type}", f"tier: {tier_of(a)}",
        f"tickers: {','.join(tickers)}", f"source: {a.source or meta.get('channel', '')}",
        f"url: {a.url or ''}", f"item_date: {a.date}", f"added: {datetime.now():%Y-%m-%d %H:%M}",
        f"added_by: add_item.py", f"sha256: {sha}",
        f"title: {meta.get('title', '')}", "---", "",
        f"why it matters: {a.why}", ""])


DEST_ROOTS = {"transcripts", "references"}   # outside material never goes into filings\ (Tier 1)


def check_dest_subdir(rel):
    """Validate a folder chosen by the owner, relative to the ticker folder -> normalised 'a\\b'.
    First part must be transcripts or references; parts English letters/digits/_/- only (no spaces, no '..')."""
    parts = [p for p in re.split(r"[\\/]+", (rel or "").strip()) if p]
    if not parts:
        raise ValueError("empty folder")
    if re.match(r"^[A-Za-z]:", parts[0]) or (rel or "").strip().startswith(("\\", "/")):
        raise ValueError("must be relative to the ticker folder, not an absolute path")
    if parts[0] not in DEST_ROOTS:
        raise ValueError(f"must start with {' or '.join(sorted(DEST_ROOTS))} (got '{parts[0]}')")
    for p in parts:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", p):
            raise ValueError(f"folder name '{p}' must be English letters, digits, _ or - (no spaces)")
    return "\\".join(parts)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", required=True, help="one or more, comma separated")
    ap.add_argument("--type", required=True, choices=sorted(ALLOWED))
    ap.add_argument("--why", required=True, help="one line: why this is useful for analysis")
    ap.add_argument("--source", help="who wrote/said it (broker, guru name, channel)")
    ap.add_argument("--url")
    ap.add_argument("--file")
    ap.add_argument("--text", help="pasted text")
    ap.add_argument("--date", help="item date YYYY-MM-DD (default: video/page date or today)")
    ap.add_argument("--guru", help="GURU only: the guru's short English name (e.g. pop, eaw) -> references\\guru\\<name>\\")
    ap.add_argument("--management", action="store_true", help="INTERVIEW/VIDEO where company management speaks -> transcripts\\")
    ap.add_argument("--market", default="TH")
    ap.add_argument("--create-folder", action="store_true", help="allow creating a ticker folder that does not exist")
    ap.add_argument("--dest-subdir", help="override the routed folder, relative to the ticker folder; must start with "
                                          "transcripts or references, English names, no spaces (e.g. references\\media)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()

    tickers = [t.strip().upper() for t in a.ticker.split(",") if t.strip()]
    if a.type == "GURU":
        if not a.guru or not GURU_NAME.match(a.guru.strip()):
            sys.exit("GURU needs --guru NAME: English letters, digits, _ or - (no spaces), up to 30 characters")
        a.guru = a.guru.strip().lower()
        a.dest_subdir = a.dest_subdir or f"references\\guru\\{a.guru}"
        a.source = a.source or a.guru
    if sum(bool(x) for x in (a.file, a.text, a.url)) == 0:
        sys.exit("give at least one of --file, --text, --url")
    if a.dest_subdir:
        try:
            a.dest_subdir = check_dest_subdir(a.dest_subdir)
        except ValueError as e:
            sys.exit(f"--dest-subdir refused: {e}")
    with Receipt("add_item", ",".join(tickers), actor=a.actor) as r:
        meta, ext, payload, key = {}, ".md", None, None
        # 1) get the content
        if a.file:
            src = Path(a.file)
            if not src.is_file():
                raise RuntimeError(f"file not found: {src}")
            payload, ext = src.read_bytes(), src.suffix.lower() or ".bin"
            sha = registry.sha256_of(src)
            key = f"file:{sha}"
        elif a.text:
            payload = a.text.encode("utf-8")
        elif is_youtube(a.url):
            text, meta = fetch_youtube(a.url)
            payload, ext = f"# {meta['title']}\n\n{text}\n".encode("utf-8"), ".md"
            key = f"yt:{meta['id'] or yt_id(a.url)}"
        else:
            text, meta = fetch_web(a.url)
            payload = f"# {meta.get('title','')}\n\n{text}\n".encode("utf-8")
        r.fetched(1)
        sha = hashlib.sha256(payload).hexdigest()
        if key is None:
            key = f"url:{registry.norm_url(a.url)}" if a.url and not a.text else f"sha:{sha}"
        a.date = a.date or meta.get("date") or date.today().isoformat()
        slug = slugify(a.source or meta.get("channel") or (a.url and registry.norm_url(a.url).split("/")[0]))
        if a.type == "GURU" and slug.lower() != a.guru:
            slug = f"{a.guru}-{slug}"
        folder = a.dest_subdir or naming.folder_for(a.type, a.management)
        for t in tickers:
            tdir = ticker_dir(t, a.market)
            if not tdir.is_dir() and not a.create_folder:
                r.fail(f"{t}: folder {tdir} does not exist (use --create-folder if the ticker is right)")
                continue
            hit = registry.find_live(f"{key}|{t}")
            if hit:
                print(f"DUPLICATE {t}: already added as {hit[1]}")
                r.duplicate()
                continue
            name = naming.make_name(a.date, a.type, slug=slug, ext=ext)
            dest = tdir / folder / name
            v = 1
            while dest.exists():
                v += 1
                dest = tdir / folder / naming.make_name(a.date, a.type, slug=slug, version=v, ext=ext)
            if a.dry_run:
                print(f"DRY-RUN {t}: would write {dest}  (+ .card.md), key={key}")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payload)
            cardp = dest.with_name(dest.stem + ".card.md")
            cardp.write_text(card(dest.name, a, tickers, sha, meta), encoding="utf-8")
            ok = r.verify_file(dest) and r.verify_file(cardp) and registry.sha256_of(dest) == sha
            if not ok:
                r.verify_true(False, f"{t}: written file hash differs")
                continue
            registry.register(f"{key}|{t}", dest, a.type, t, sha)
            if dest.suffix.lower() in {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}:
                import ocr_lake                 # .txt twin now, so agents and readers never skip a PDF / picture
                print(f"TEXT {t}: {dest.with_suffix('.txt').name} -> {ocr_lake.twin_for(dest, log=lambda m: None)}")
            if a.market == "TH":                # MANIFEST.md + manifest.json are derived: rebuild, never append
                import rebuild_index
                rebuild_index.build([t], quiet=True)
            else:                               # rebuild_index covers the TH lake only
                with (tdir / "MANIFEST.md").open("a", encoding="utf-8") as m:
                    m.write(f"| {folder} | {dest.name} | {dest.stat().st_size} |\n")
            r.new()
            print(f"ADDED {t}: {dest}")


if __name__ == "__main__":
    main()
