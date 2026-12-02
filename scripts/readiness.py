r"""readiness.py - is a stock's data ready to use? Local reads only (lake folders, INDEX.csv, SQLite caches); no network.

    python -X utf8 scripts\readiness.py VIH                 # table of checks
    python -X utf8 scripts\readiness.py VIH CPALL --json    # machine-readable

Checks (light 🟢 ok · 🟡 behind / to do · 🔴 problem · ⚪ not applicable / never):
  lake        lake folder exists
  filings     newest FS and MD&A period vs the quarter that should already be out
              (quarter end + 45 days; Q4 / annual + 60 days)
  oppday      newest Oppday transcript period
  thaivi      last ThaiVI fetch (data\thaivi.db) and ThaiVI files in references\
  broker      broker papers in the lake (data\broker_research.db)
  index       INDEX.csv rows == files on disk, and MANIFEST.md newer than the newest file
  nlm_pack    _nlm_staged\manifest.json exists and holds every lake filing / transcript the packer would take
  nlm_book    notebook in notebooks-index.md, and every staged source verified in it (registry nlm:<id>:<sha>);
              if the last nlm_sync stopped for the owner (_nlm_staged\nlm_blocked.json), says why
"""
import argparse, csv, json, re, sqlite3, sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common                                        # noqa: E402
import fiscal                                        # noqa: E402
from common import LAKE, ticker_dir                  # noqa: E402

FOLDERS = ("filings", "transcripts", "references")
_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_(FS|MDA|One-Report|Oppday)_(Q[1-4]-\d{4}|FY-\d{4}|\d{4})")
_DEADLINE = {1: (5, 15), 2: (8, 14), 3: (11, 14)}    # Q4 / annual: 1 March of the next year
GREEN, YELLOW, RED, GREY = "🟢", "🟡", "🔴", "⚪"
WAIT = "🔵"   # NotebookLM: new data waits for the owner's Update NotebookLM (daily_run runs --nlm off) - not an error


# ---------------------------------------------------------------- periods
def expected_quarter(today=None, ticker=None):
    """(B.E. year, quarter) of the newest quarter whose filing deadline has passed (quarter 4 = full year).
    A non-December fiscal year (config/fiscal_year_end.csv) uses fiscal.py: start-year tokens, +45 / +60 days."""
    today = today or date.today()
    if fiscal.fy_end_month(ticker) != 12:
        for per, _end in fiscal.recent_period_ends(today, ticker, 8):
            if today >= fiscal.deadline(per, ticker):
                tag, y = per.split("-")
                return int(y), 4 if tag == "FY" else int(tag[1])
    y = today.year
    for yy, q in ((y, 3), (y, 2), (y, 1), (y - 1, 4), (y - 1, 3)):
        due = date(yy + 1, 3, 1) if q == 4 else date(yy, *_DEADLINE[q])
        if today >= due:
            return yy + 543, q
    return y - 2 + 543, 4


def period_index(period):
    """'Q3-2569' -> 2569*4+3, 'FY-2569' -> 2569*4+4; anything else -> None."""
    m = re.fullmatch(r"Q([1-4])-(\d{4})", period or "")
    if m:
        return int(m.group(2)) * 4 + int(m.group(1))
    m = re.fullmatch(r"FY-(\d{4})", period or "")
    return int(m.group(1)) * 4 + 4 if m else None


def latest(folder, kind):
    """Newest period (by period, then date) of a document type in a lake folder -> (period, date) or (None, None)."""
    best, key = (None, None), None
    if folder.is_dir():
        for f in folder.iterdir():
            m = _NAME.match(f.name)
            if m and m.group(2) == kind:
                k = (period_index(m.group(3)) or 0, m.group(1))
                if key is None or k > key:
                    key, best = k, (m.group(3), m.group(1))
    return best


def _lag_light(period, exp_idx, ok_lag=0, warn_lag=1):
    idx = period_index(period)
    if idx is None:
        return RED
    lag = exp_idx - idx
    return GREEN if lag <= ok_lag else YELLOW if lag <= warn_lag else RED


def _row(name, light, text, fix=None):
    return {"check": name, "light": light, "text": text, "fix": fix}


# ---------------------------------------------------------------- the checks
def check_filings(base, exp):
    exp_idx = exp[0] * 4 + exp[1]
    fs, mda = latest(base / "filings", "FS"), latest(base / "filings", "MDA")
    if not fs[0] and not mda[0]:
        return _row("filings", RED, "no FS or MD&A in the lake", "fetch_set")
    lights = [_lag_light(fs[0], exp_idx) if fs[0] else RED, _lag_light(mda[0], exp_idx) if mda[0] else YELLOW]
    light = RED if RED in lights else YELLOW if YELLOW in lights else GREEN
    rep = latest(base / "filings", "One-Report")
    text = (f"FS {fs[0] or 'none'} · MD&A {mda[0] or 'none'} · One Report {rep[0] or 'none'} "
            f"(expected Q{exp[1]}-{exp[0]})")
    return _row("filings", light, text, None if light == GREEN else f"fetch_set --period {exp[0]}Q{exp[1]}")


def check_oppday(base, exp):
    opp = latest(base / "transcripts", "Oppday")
    if not opp[0]:
        return _row("oppday", GREY, "no Oppday transcript (not every company presents)", "fetch_set")
    light = _lag_light(opp[0], exp[0] * 4 + exp[1], ok_lag=1, warn_lag=2)
    return _row("oppday", light, f"newest {opp[0]} ({opp[1]})", None if light == GREEN else "fetch_set")


def check_thaivi(base, T):
    last = None
    db = common.DATA_DIR / "thaivi.db"
    if db.is_file():
        try:
            c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
            last = c.execute("SELECT MAX(last_fetched) FROM topics WHERE ticker=?", (T,)).fetchone()[0]
            c.close()
        except sqlite3.Error:
            pass
    files = [f for f in (base / "references").iterdir() if "_THAIVI_" in f.name] if (base / "references").is_dir() else []
    if not last:
        return _row("thaivi", GREY, f"never fetched · {len(files)} ThaiVI files in references", "fetch_thaivi")
    try:
        age = (datetime.now() - datetime.fromisoformat(str(last)[:19])).days
    except ValueError:
        age = 999
    light = GREEN if age <= 7 else YELLOW if age <= 30 else RED
    return _row("thaivi", light, f"last fetch {str(last)[:10]} ({age} d ago) · {len(files)} ThaiVI files in references",
                None if light == GREEN else "fetch_thaivi")


def check_broker(T):
    db = common.DATA_DIR / "broker_research.db"
    n, newest = 0, None
    if db.is_file():
        try:
            c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
            n, newest = c.execute("""SELECT COUNT(*), MAX(p.publish_date) FROM research_papers p
                                     JOIN paper_tickers t ON t.paper_id=p.paper_id
                                     WHERE t.ticker=? AND p.status IN ('ok','scan')""", (T,)).fetchone()
            c.close()
        except sqlite3.Error:
            pass
    if not n:
        return _row("broker", GREY, "no broker papers yet", "fetch_broker")
    try:
        age = (date.today() - date.fromisoformat(str(newest)[:10])).days
    except ValueError:
        age = 999
    light = GREEN if age <= 90 else YELLOW
    return _row("broker", light, f"{n} papers · newest {newest}", None if light == GREEN else "fetch_broker")


def lake_files(base):
    """{'filings/<rel>', ...} for every file in the three lake folders (what rebuild_index indexes)."""
    out = {}
    for sub in FOLDERS:
        d = base / sub
        if d.is_dir():
            for f in d.rglob("*"):
                if f.is_file():
                    out[f"{sub}/{f.relative_to(d).as_posix()}"] = f
    return out


def index_rows(T):
    idx = LAKE / "INDEX.csv"
    if not idx.is_file():
        return set()
    with idx.open(encoding="utf-8", newline="") as h:
        return {f"{r['folder']}/{r['file'].replace(chr(92), '/')}" for r in csv.DictReader(h) if r.get("ticker") == T}


def check_index(base, T):
    files = lake_files(base)
    rows = index_rows(T)
    missing, extra = sorted(set(files) - rows), sorted(rows - set(files))
    man = base / "MANIFEST.md"
    gen = None
    if man.is_file():
        m = re.search(r"^generated: (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", man.read_text(encoding="utf-8", errors="replace"), re.M)
        gen = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M") if m else None
    newest = max((f.stat().st_mtime for f in files.values()), default=0)
    manifest_old = gen is None or (newest and gen + timedelta(minutes=1) < datetime.fromtimestamp(newest))
    if not files:
        return _row("index", GREY, "no lake files to index", None)
    if not missing and not extra and not manifest_old:
        return _row("index", GREEN, f"{len(files)} files indexed · MANIFEST {gen:%Y-%m-%d %H:%M}", None)
    bits = ([f"{len(missing)} not in INDEX.csv"] if missing else []) + ([f"{len(extra)} indexed but gone"] if extra else []) \
        + (["MANIFEST.md older than newest file" if gen else "no MANIFEST.md"] if manifest_old else [])
    return _row("index", RED if missing or extra else YELLOW, " · ".join(bits), "rebuild_index")


def unstaged_files(tdir, T):
    """(manifest or None, sorted lake files the packer would take that are not in the staged pack). File names only:
    cheap (no text read). Same rule as nlm_sync's 'LAKE NEWER THAN STAGED PACK' check."""
    import nlm_packer
    man_f = tdir / "_nlm_staged" / "manifest.json"
    man = json.loads(man_f.read_text(encoding="utf-8")) if man_f.is_file() else None
    cands, skipped = nlm_packer.collect(tdir)
    kept = nlm_packer.pick(cands, skipped)
    want = {f"{c['layer']}/{c['path'].name}": c for c in kept}
    had = {f for s in (man or {}).get("sources", []) for f in s["files"]}
    # a re-dated copy of a document already staged (same type + period + subtype, e.g. the One Report under its
    # real publish date) is not new content: --delta could not add it anyway (same source name). Not counted.
    def key(rel):
        i = nlm_packer.parse(Path(rel))
        return (rel.split("/")[0], i["type"], i["period"], i["subtype"]) if i else None
    staged_keys = {key(f) for f in had}
    new = sorted(f for f, c in want.items() if f not in had and key(f) not in staged_keys)
    return man, new, len(want)


def notebook_id(T):
    import nlm_sync
    row = nlm_sync.read_index().get(T)
    return row[1] if row else None


def check_nlm(tdir, T):
    man, unstaged, wanted = unstaged_files(tdir, T)
    if man is None:
        pack = _row("nlm_pack", WAIT if wanted else GREY,
                    f"not packed yet ({wanted} filings / transcripts would be staged)" if wanted else "nothing to pack",
                    "nlm_update" if wanted else None)
    elif unstaged:
        pack = _row("nlm_pack", WAIT, f"{len(unstaged)} new lake file(s) not staged, e.g. {unstaged[0]}", "nlm_update")
    else:
        pack = _row("nlm_pack", GREEN, f"{len(man['sources'])} staged sources cover all {wanted} files", None)

    nid = notebook_id(T)
    status_f = tdir / "nlm_status.json"
    status = json.loads(status_f.read_text(encoding="utf-8")) if status_f.is_file() else {}
    import nlm_sync
    block = nlm_sync.read_block(tdir / "_nlm_staged") if man else None
    if block:
        when = block.get("checked", "")[:16].replace("T", " ")
        bid = (block.get("notebook_id") or "?")[:8]
        if block.get("reason") == "over_limit":
            total = block.get("existing", 0) + block.get("to_add", 0)
            text = (f"notebook \"{T}\" ({bid}…) has {block.get('existing')} sources"
                    f"{' not made by this bot' if not block.get('ours') else ''}; adding {block.get('to_add')} "
                    f"-> {total} > limit {block.get('limit', 50)}. Your choice: run nlm_sync.py {T} to see the options "
                    f"(checked {when})")
        else:
            text = (f"a notebook named \"{T}\" ({bid}…) already exists but was not made by this bot "
                    f"({block.get('existing')} sources). Your choice: run nlm_sync.py {T} to see the options "
                    f"(checked {when})")
        # fix stays nlm_update: after the owner acts in NotebookLM, re-running it re-checks and clears this note
        book = _row("nlm_book", YELLOW, text, "nlm_update")
    elif not nid:
        book = _row("nlm_book", GREY if man is None else WAIT,
                    "no notebook yet (nlm_update will create one)" if man else "no notebook yet",
                    "nlm_update" if man else None)
    else:
        import registry
        sources = (man or {}).get("sources", [])
        not_up = [s["name"] for s in sources if not registry.find(source_key=f"nlm:{nid}:{s['sha256']}")]
        errs = status.get("errors") or []
        when = status.get("finished", "")[:16].replace("T", " ")
        if not_up:
            book = _row("nlm_book", WAIT, f"{len(not_up)} staged source(s) not in the notebook, e.g. {not_up[0]}", "nlm_update")
        elif errs:
            book = _row("nlm_book", RED, f"last sync {when} had {len(errs) if isinstance(errs, list) else errs} error(s)",
                        "nlm_update")
        else:
            book = _row("nlm_book", GREEN, f"notebook {nid[:8]}… · {len(sources)} sources verified · last sync {when}", None)
    return [pack, book]


def check(T, market="TH", today=None):
    """All checks for one ticker -> list of rows {check, light, text, fix}."""
    T = T.upper()
    base = ticker_dir(T, market)
    if not base.is_dir():
        return [_row("lake", RED, f"no lake folder {base}", "new_stock")]
    exp = expected_quarter(today, T)
    rows = [_row("lake", GREEN, str(base), None), check_filings(base, exp), check_oppday(base, exp),
            check_thaivi(base, T), check_broker(T), check_index(base, T)]
    try:
        rows += check_nlm(base, T)
    except Exception as e:                     # a broken manifest must not hide the other checks
        rows.append(_row("nlm_pack", RED, f"cannot read NotebookLM state: {e}", None))
    return rows


def worst(lights):
    for l in (RED, YELLOW, WAIT, GREEN):
        if l in lights:
            return l
    return GREY


def summary(T, market="TH"):
    """Three lights for the Status page: raw data, index, NotebookLM."""
    rows = {r["check"]: r for r in check(T, market)}
    if "filings" not in rows:
        return {"raw": RED, "index": GREY, "notebooklm": GREY}
    raw = worst([rows[k]["light"] for k in ("filings", "oppday", "thaivi", "broker") if rows[k]["light"] != GREY])
    return {"raw": raw, "index": rows["index"]["light"],
            "notebooklm": worst([rows[k]["light"] for k in ("nlm_pack", "nlm_book") if k in rows])}


def line(T, rows=None):
    rows = rows or check(T)
    return f"{T}: " + " ".join(f"{r['check']} {r['light']}" for r in rows)


def main():
    ap = argparse.ArgumentParser(description="Readiness of a stock's data (local checks, no network)")
    ap.add_argument("tickers", nargs="+", help="tickers, space or comma separated")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()
    tickers = [t.strip().upper() for x in a.tickers for t in x.split(",") if t.strip()]
    result = {T: check(T) for T in tickers}
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        for T, rows in result.items():
            print(f"\n== readiness {T} ==")
            for r in rows:
                print(f"  {r['light']} {r['check']:<9} {r['text']}" + (f"   -> {r['fix']}" if r["fix"] else ""))
    bad = sum(r["light"] == RED for rows in result.values() for r in rows)
    common.audit(",".join(tickers) if len(tickers) <= 5 else f"{len(tickers)} tickers", "readiness_check",
                 status="SUCCESS" if not bad else "WARNING", actor=a.actor)
    return 0


if __name__ == "__main__":
    sys.exit(main())
