"""Rebuild the lake-wide index and register every lake file in the registry.

python -X utf8 rebuild_index.py            # all tickers in D:\\data_lake\\TH
python -X utf8 rebuild_index.py CPAXT      # one ticker

Writes D:\\data_lake\\INDEX.csv (ticker, folder, file, type, period, date, size, sha256, storage, origin)
and per ticker MANIFEST.md (for people) + manifest.json (for programs), both derived and rewritten each time.
'storage' = copy, or link (a *.link.md pointer file that stands for a PDF kept in Thstock).
Registry key format matches add_item.py:  file:<sha256>|<TICKER>  -> duplicates are recognised later.

Per file the manifest says:
  role    original | text-twin (the .txt of an original with the same name) | card (*.card.md) |
          derived (built from other lake files: references/oppday_text, folders starting with '_')
  txt     for PDF / Word / Excel originals: yes | scan (no text layer, needs OCR) | no ; else n/a
  status  canonical | duplicate (same bytes as `duplicate_of`) | unresolved (same name with _vN but different
          content; decide in data/canonical_overrides.json) | superseded / anything set in the overrides file
  fetched first time the registry saw these bytes (else file date) ; source  URL or original path when known
  event_date  Oppday: the event day. FS: the SET filing day (file names carry the period end) - from data/file_facts.json
  renamed_from  earlier lake name(s) of a renamed file (data/file_facts.json; only present when renamed)
"""
import csv, json, re, sqlite3, sys
from datetime import datetime
from pathlib import Path
import registry
from common import LAKE, DATA_DIR, MIGRATION_DIR, audit

NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_([A-Za-z0-9-]+?)_(Q[1-4]-\d{4}|FY-\d{4}|\d{4})?(?:_|\.|$)")
FOLDERS = ("filings", "transcripts", "references")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}      # text twin by OCR (ocr_lake.py)
ORIGINAL_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"} | IMAGE_EXT
VERSION = re.compile(r"_v(\d+)$")
OVERRIDES = DATA_DIR / "canonical_overrides.json"
FACTS = DATA_DIR / "file_facts.json"      # bot-recorded facts a file name cannot carry (event_date, renamed_from)


def load_facts():
    """{TICKER: {'folder/file': {'event_date': 'YYYY-MM-DD', 'renamed_from': [...]}}}"""
    if not FACTS.is_file():
        return {}
    return {k.upper(): v for k, v in json.loads(FACTS.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def record_facts(t, facts, renames=None):
    """facts: {'folder/file': {field: value}} merged in; renames: [(old 'folder/file', new 'folder/file')] moves the
    facts of the old name to the new one and appends the old name to renamed_from. Never drops a recorded fact."""
    data = json.loads(FACTS.read_text(encoding="utf-8")) if FACTS.is_file() else {
        "_doc": "Facts a file name cannot carry, recorded by the bot. Read by rebuild_index.py into manifest.json."}
    tk = data.setdefault(t.upper(), {})
    for old, new in renames or []:
        rec = tk.pop(old, {})
        rec["renamed_from"] = list(dict.fromkeys(rec.get("renamed_from", []) + [old.rsplit("/", 1)[-1]]))
        tk.setdefault(new, {}).update(rec)
    for k, v in (facts or {}).items():
        tk.setdefault(k, {}).update(v)
    FACTS.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


COLS =("folder", "file", "type", "period", "date", "event_date", "lang", "role", "txt", "status", "fetched", "source", "bytes")


def origins():
    """new_path -> original path, from the migration mapping files."""
    out = {}
    for f in MIGRATION_DIR.glob("mapping*.csv"):
        with f.open(encoding="utf-8", newline="") as h:
            for r in csv.DictReader(h):
                if r.get("new_path"):
                    out[r["new_path"].replace("/", "\\").lower()] = r.get("old_path", "")
    return out


def link_origin(p: Path):
    for line in p.read_text(encoding="utf-8").splitlines()[:12]:
        if line.startswith("origin:"):
            return line.split(":", 1)[1].strip()
    return ""


def registry_info():
    """(sha256 -> (first_seen, source), (TICKER, bytes) -> Thstock path). Source: a fetch URL (url:/irweb:/yt: keys)
    beats a Thstock path. thstock: keys carry no sha256 (key = thstock:<T>/<file>|<bytes>|<mtime>), so they are
    matched by ticker + size, and only when that size is unique for the ticker."""
    out, by_size, clash = {}, {}, set()
    if not registry.DB.is_file():
        return out, by_size
    c = sqlite3.connect(registry.DB)
    try:
        for key, sha, path, seen in c.execute("SELECT source_key, sha256, path, first_seen FROM items"):
            m = re.match(r"thstock:([^/]+)/.*\|(\d+)\|\d+$", key)
            if m and not sha:
                k = (m.group(1).upper(), int(m.group(2)))
                if k in by_size and by_size[k] != path:
                    clash.add(k)
                by_size[k] = path
                continue
            first, src = out.get(sha, ("", ""))
            first = min(first, seen or "") if first else (seen or "")
            kind, _, body = key.partition(":")
            if kind in ("url", "irweb"):
                src = "https://" + body.rsplit("|", 1)[0]
            elif kind == "yt" and not src.startswith("http"):
                src = "https://youtu.be/" + body.rsplit("|", 1)[0]
            elif kind == "thstock" and not src:
                src = path
            out[sha] = (first, src)
    finally:
        c.close()
    for k in clash:
        by_size.pop(k, None)
    return out, by_size


def broker_urls():
    """lake-relative path -> portal URL, from the broker research DB (papers fetched from Settrade etc.)."""
    db = DATA_DIR / "broker_research.db"
    if not db.is_file():
        return {}
    try:
        c = sqlite3.connect(db)
        try:
            return {p.replace("\\", "/").lower(): u for p, u in
                    c.execute("SELECT rel_path, source_url FROM research_papers WHERE source_url IS NOT NULL AND source_url<>''")}
        finally:
            c.close()
    except sqlite3.Error:
        return {}


def load_overrides():
    """{TICKER: {'folder/file': {status, lang, note, ...}}} - owner decisions the file names cannot carry."""
    if not OVERRIDES.is_file():
        return {}
    return {k.upper(): v for k, v in json.loads(OVERRIDES.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def stem_of(name):
    for suf in (".pdf.link.md", ".card.md"):
        if name.endswith(suf):
            return name[: -len(suf)]
    return name.rsplit(".", 1)[0] if "." in name else name


def is_original_doc(name):
    return name.endswith(".pdf.link.md") or Path(name).suffix.lower() in ORIGINAL_EXT


def pdf_has_text(path: Path) -> bool:
    try:
        import pymupdf
        with pymupdf.open(path) as d:
            return sum(len(d[i].get_text().strip()) for i in range(min(3, d.page_count))) >= 50
    except Exception:
        return True                     # unreadable -> do not claim 'scan'


QUARTER_CHECKED = re.compile(r"_Oppday_Q[1-4]-\d{4}_slides|_JUMP-plus_Q[1-4]-\d{4}_progress")
_ORD = {"1st": 1, "first": 1, "2nd": 2, "second": 2, "3rd": 3, "third": 3, "4th": 4, "fourth": 4}
_QPATS = (
    re.compile(r"(?<![\w.])([1-4])Q\s*'?(20\d\d|\d\d)(?!\d)"),                            # 2Q 2025, 2Q25
    re.compile(r"(?<![\w.])Q([1-4])\s*[/'’-]?\s*(20\d\d|\d\d)(?!\d)"),                   # Q2/2025, Q2 2025, Q2'25
    re.compile(r"\b(1st|2nd|3rd|4th|first|second|third|fourth)\s+quarter\s+(?:of\s+)?(?:year\s+)?(20\d\d)", re.I),
    re.compile(r"ไตรมาส(?:ที่)?\s*([1-4])\s*(?:/|ปี|ประจำปี)?\s*(?:พ\.ศ\.)?\s*(25\d\d|20\d\d)"),
)
# a cover line that is only "FY2023" or "2024" = full-year (Q4) deck. RPH reuses an old cover subtitle
# ("Opportunity Day Presentation Q2/2023") under the real year heading, so the year heading must count.
_FY_LINE = re.compile(r"(?m)^\s*(?:FY\s?)?(20\d\d)\s*$")


def period_quarter(per):
    """'Q2-2569' -> (2, 2026); anything else -> None."""
    m = re.fullmatch(r"Q([1-4])-(\d{4})", per)
    return (int(m.group(1)), int(m.group(2)) - 543) if m else None


def page1_quarters(text):
    """{(quarter, CE year)} named on page 1 (empty when page 1 names none: then nothing is claimed)."""
    out = set()
    for rx in _QPATS:
        for q, y in rx.findall(text or ""):
            q = _ORD.get(q.lower(), q) if not str(q).isdigit() else int(q)
            y = int(y)
            y = 2000 + y if y < 100 else (y - 543 if y > 2400 else y)
            out.add((int(q), y))
    half = re.search(r"half[\s-]*year|\b1H\b|\b6M\b|ครึ่งปี", text or "", re.I)     # MEGA: "Half Year\n2023"
    out |= {(2 if half else 4, int(y)) for y in _FY_LINE.findall(text or "")}
    return out


def _read_page1(path):
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError:
        return ""
    m = re.search(r"<!-- page 1 -->(.*?)(?:<!-- page 2 -->|$)", raw, re.S)
    return (m.group(1) if m else raw)[:3000]


def classify(files, overrides=None):
    """files: list of dicts with folder, file (relative, '/' separated), sha256. Adds role, of, txt, lang, version,
    status, duplicate_of, note in place and returns the list. Pure: reads no disk except pdf_has_text for PDFs
    that lack a twin (dict key 'path' when present)."""
    overrides = overrides or {}
    key = lambda e: f"{e['folder']}/{e['file']}"
    by_dir = {}
    for e in files:
        d, _, n = e["file"].rpartition("/")
        e["_dir"], e["_name"] = (e["folder"], d), n
        by_dir.setdefault(e["_dir"], {})[n] = e
    # ---- role, twin, txt
    for e in files:
        n, sib = e["_name"], by_dir[e["_dir"]]
        st = stem_of(n)
        e.update(role="original", of="", txt="n/a", note="")
        m = VERSION.search(st)
        e["version"] = int(m.group(1)) if m else 1
        toks = st.split("_")
        e["lang"] = "en" if any(t == "en" or t.endswith("-en") for t in toks) else ""
        if n.endswith(".card.md"):
            e["role"], e["of"] = "card", ", ".join(x for x in sib if x != n and stem_of(x) == st and is_original_doc(x))
        elif any(p.startswith("_") for p in e["file"].split("/")[:-1]) or e["file"].startswith("oppday_text/"):
            e["role"] = "derived"
            if e["file"].startswith("oppday_text/"):
                e["of"] = ", ".join(f"transcripts/{x['file']}" for x in files if x["folder"] == "transcripts"
                                    and x["file"].startswith(n[:10] + "_Oppday_") and x["file"].endswith(".md"))
        elif n.endswith(".txt") and any(is_original_doc(x) and stem_of(x) == st for x in sib):
            e["role"] = "text-twin"
            e["of"] = ", ".join(sorted(x for x in sib if is_original_doc(x) and stem_of(x) == st))
            if "," in e["of"]:
                e["note"] = "text made from one of these; which one is not recorded"
        elif is_original_doc(n):
            twin = (st + ".txt") in sib
            if twin:
                e["txt"] = "yes"
            elif n.lower().endswith(".pdf") and e.get("path") and not pdf_has_text(Path(e["path"])):
                e["txt"] = "scan"
                e["note"] = "image-only PDF: no text twin until it is OCR'd (ocr_lake.py)"
            elif Path(n).suffix.lower() in IMAGE_EXT:
                e["txt"] = "scan"
                e["note"] = "image: no text twin until it is OCR'd (ocr_lake.py)"
            else:
                e["txt"] = "no"
    # ---- duplicates: same bytes in the same ticker; the plainest name (no _vN, shortest) stays canonical
    for e in files:
        e.update(status="canonical", duplicate_of="")
    by_sha = {}
    for e in files:
        if e["role"] not in ("card", "derived"):     # derived packs copy text on purpose
            by_sha.setdefault(e["sha256"], []).append(e)
    for grp in by_sha.values():
        if len(grp) > 1:
            grp.sort(key=lambda x: (x["role"] == "derived", x["version"], len(x["file"]), x["file"]))
            for x in grp[1:]:
                x["status"], x["duplicate_of"] = "duplicate", key(grp[0])
    # ---- same name, _vN, different bytes: the name cannot say which is right -> unresolved until the owner decides
    vgroups = {}
    for e in files:
        if e["role"] == "original" and e["status"] == "canonical":
            base = VERSION.sub("", stem_of(e["_name"]))
            vgroups.setdefault((e["_dir"], base, e["_name"][len(stem_of(e["_name"])):]), []).append(e)
    for grp in vgroups.values():
        if len({x["sha256"] for x in grp}) > 1:
            for x in grp:
                x["status"] = "unresolved"
                x["note"] = "same name as " + ", ".join(y["_name"] for y in grp if y is not x) + " with other content"
    # ---- page-1 quarter check: a deck named Q2 whose cover says "1Q 2025 results" (BH 2026-11-18) is wrong-quarter
    for e in files:
        if e["role"] == "original" and e["status"] in ("canonical", "unresolved") and QUARTER_CHECKED.search(e["_name"]):
            twin = by_dir[e["_dir"]].get(stem_of(e["_name"]) + ".txt")
            seen = page1_quarters(twin.get("text") if twin and "text" in twin else
                                  _read_page1(Path(twin["path"])) if twin and twin.get("path") else "")
            want = period_quarter(e.get("period") or "")
            if seen and want and want not in seen:
                found = ", ".join(f"Q{q}/{y}" for q, y in sorted(seen))
                e["status"] = "wrong-quarter"
                e["note"] = f"named Q{want[0]}/{want[1]} but page 1 says {found}" + (f"; {e['note']}" if e["note"] else "")
    # ---- owner overrides, then twins / cards follow their original
    ov = {k.replace("\\", "/"): v for k, v in overrides.items()}
    for e in files:
        if key(e) in ov:
            e.update({k: v for k, v in ov[key(e)].items() if k in ("status", "lang", "note", "duplicate_of")})
    for e in files:
        if e["role"] in ("text-twin", "card") and e["of"] and "," not in e["of"] and key(e) not in ov:
            orig = by_dir[e["_dir"]].get(e["of"])
            if orig and e["status"] == "canonical":
                e["status"] = orig["status"]
                e["lang"] = orig["lang"] or e["lang"]
                if orig["status"] != "canonical" and not e["note"]:
                    e["note"] = f"follows {orig['_name']}"
    # Oppday: one event, one date. Older slides were named by the PDF date (often the day before); the
    # transcript carries the event date, so every Oppday file of that period gets event_date from it.
    ev = {}
    for e in files:
        if e.get("type") == "Oppday" and e["role"] == "original" and e["_name"].endswith(".md") and e.get("period"):
            ev.setdefault(e["period"], e.get("date", ""))
    for e in files:
        if e.get("type") == "Oppday":
            e["event_date"] = ev.get(e.get("period"), "") or e.get("date", "")
            if e["event_date"] != e.get("date") and e["role"] != "derived":
                e["note"] = (e["note"] + "; " if e["note"] else "") + f"event date {e['event_date']} (file name has {e.get('date')})"
    for e in files:
        e.pop("_dir", None), e.pop("_name", None)
    return files


def apply_facts(files, facts):
    """event_date / renamed_from from data/file_facts.json (keys present only when a fact is recorded)."""
    for e in files:
        f = (facts or {}).get(f"{e['folder']}/{e['file']}")
        if f:
            for k in ("event_date", "renamed_from"):
                if f.get(k):
                    e[k] = f[k]


def _cell(v):
    return str(v).replace("|", "\\|")


def manifest_md(t, gen, files):
    issues = []
    for e in files:
        if e["status"] == "duplicate":
            issues.append(f"- duplicate: `{e['folder']}/{e['file']}` = `{e['duplicate_of']}`")
        elif e["status"] == "unresolved":
            issues.append(f"- unresolved: `{e['folder']}/{e['file']}` ({e['note']})")
        elif e["status"] not in ("canonical", "duplicate") and e["role"] == "original":
            issues.append(f"- {e['status']}: `{e['folder']}/{e['file']}` ({e['note']})")
        if e["txt"] in ("no", "scan"):
            issues.append(f"- no text twin ({e['txt']}): `{e['folder']}/{e['file']}`")
    out = [f"# MANIFEST {t}", "", f"generated: {gen}", "",
           "Machine-readable copy: `manifest.json`. role / txt / status are explained in mydata_bot/scripts/rebuild_index.py.",
           ""]
    if issues:
        out += [f"## Issues ({len(issues)})", ""] + issues + [""]
    out += ["## Files", "", "| " + " | ".join(COLS) + " |", "|" + "---|" * len(COLS)]
    for e in files:
        out.append("| " + " | ".join(_cell(e.get(c, "")) for c in COLS) + " |")
    return "\n".join(out) + "\n"


def build(tickers=None, quiet=False):
    org = origins()
    reg, thstock_by_size = registry_info()
    burl = broker_urls()
    ovr = load_overrides()
    facts = load_facts()
    th = LAKE / "TH"
    tickers = tickers or sorted(p.name for p in th.iterdir() if p.is_dir())
    rows = []
    for t in tickers:
        base = th / t
        files = []
        for sub in FOLDERS:
            d = base / sub
            if not d.is_dir():
                continue
            for f in sorted(d.rglob("*")):
                if not f.is_file():
                    continue
                m = NAME.match(f.name)
                link = f.name.endswith(".link.md")
                sha = registry.sha256_of(f)
                origin = link_origin(f) if link else org.get(str(f).replace("/", "\\").lower(), "")
                rel = str(f.relative_to(d))
                rows.append([t, sub, rel, m.group(2) if m else "", (m.group(3) or "") if m else "",
                             m.group(1) if m else "", f.stat().st_size, sha, "link" if link else "copy", origin])
                registry.register(f"file:{sha}|{t}", f, m.group(2) if m else sub, t, sha)
                seen, src = reg.get(sha, ("", ""))
                src = burl.get(f.relative_to(LAKE).as_posix().lower()) or (src if src.startswith("http") else "") \
                    or origin or src or thstock_by_size.get((t.upper(), f.stat().st_size), "")
                files.append({"folder": sub, "file": rel.replace("\\", "/"), "type": m.group(2) if m else "",
                              "period": (m.group(3) or "") if m else "", "date": m.group(1) if m else "",
                              "bytes": f.stat().st_size, "sha256": sha, "storage": "link" if link else "copy",
                              "fetched": (seen or datetime.fromtimestamp(f.stat().st_mtime).isoformat())[:10],
                              "source": src, "path": str(f)})
        classify(files, ovr.get(t.upper()))
        apply_facts(files, facts.get(t.upper()))
        for e in files:
            e.pop("path", None)
        gen = f"{datetime.now():%Y-%m-%d %H:%M}"
        counts = {}
        for e in files:
            counts[e["status"]] = counts.get(e["status"], 0) + 1
        (base / "manifest.json").write_text(json.dumps(
            {"ticker": t, "generated": gen, "counts": counts, "columns_doc": "see mydata_bot/scripts/rebuild_index.py",
             "files": files}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (base / "MANIFEST.md").write_text(manifest_md(t, gen, files), encoding="utf-8")
    # merge with existing INDEX rows of tickers not rebuilt
    idx = LAKE / "INDEX.csv"
    keep = []
    if idx.is_file():
        with idx.open(encoding="utf-8", newline="") as h:
            keep = [r for r in csv.reader(h)][1:]
        keep = [r for r in keep if r and r[0] not in tickers]
    with idx.open("w", encoding="utf-8", newline="") as h:
        w = csv.writer(h)
        w.writerow(["ticker", "folder", "file", "type", "period", "date", "size", "sha256", "storage", "origin"])
        w.writerows(keep + rows)
    audit(", ".join(tickers) if len(tickers) <= 5 else f"{len(tickers)} tickers", "rebuild_index", len(rows))
    if not quiet:
        print(f"INDEX.csv: {len(keep) + len(rows)} rows ({len(rows)} rebuilt for {', '.join(tickers)})")
    return rows


def refresh(tickers, log=print):
    """Rebuild the index only for stocks whose index is out of date (readiness check: names + MANIFEST time; cheap).
    Called by fetch_thaivi / fetch_broker after they write to the lake. Never raises. Returns the tickers rebuilt."""
    try:
        import readiness
        stale = [t for t in dict.fromkeys(t.upper() for t in tickers if t)
                 if (LAKE / "TH" / t).is_dir() and readiness.check_index(LAKE / "TH" / t, t)["light"] not in ("🟢", "⚪")]
        if stale:
            build(stale, quiet=True)
            log(f"[index] rebuilt INDEX.csv + MANIFEST.md for {', '.join(stale)}")
        return stale
    except Exception as e:
        log(f"[index] rebuild skipped: {e}")
        return []


if __name__ == "__main__":
    build(sys.argv[1:] or None)
