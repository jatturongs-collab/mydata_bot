"""nlm_sync: upload ONE ticker's staged sources (from nlm_packer) to its NotebookLM notebook (Phase 4a).

    python -X utf8 nlm_sync.py CPALL                       # dry run: shows what would happen, changes nothing
    python -X utf8 nlm_sync.py CPALL --apply               # create/reuse notebook, upload, verify, write status + index
    python -X utf8 nlm_sync.py CPALL --apply --notebook-id <id> [--allow-nonempty]

Rules:
- Notebook is named exactly <TICKER>. notebooks-index.md is checked first, then `nlm notebook list`.
  Zero matches -> create. One match -> reuse. Several -> stop and ask (never guess).
- An existing notebook that already holds sources and is not in notebooks-index.md (not made by this script) is
  NOT touched unless --allow-nonempty (owner decision); this script never deletes sources.
- Only files listed in <T>\\_nlm_staged\\manifest.json are uploaded (packer reads filings\\ + transcripts\\ only).
- Verify with `nlm source list <id> --json`: planned == verified (by title). Raw error text is kept in
  <T>\\nlm_status.json. Ends with a Receipt. Needs `nlm login` done by the owner; never prints secrets.
- When it must stop for the owner (over the 50-source limit, or a notebook it did not make), it explains why and
  the choices in plain words, and writes the reason to <T>\\_nlm_staged\\nlm_blocked.json for readiness
  (also in a dry run: that local note is the only thing a dry run writes).
"""
import argparse, json, re, subprocess, sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LAKE, ticker_dir          # noqa: E402
from receipt import Receipt                    # noqa: E402
import registry                                # noqa: E402

INDEX = LAKE / "notebooks-index.md"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
READY = {2, "ready", "READY"}   # nlm reports status 2 for processed sources (seen on existing notebooks)
LIMIT = 50                      # NotebookLM: max sources per notebook
BLOCK_FILE = "nlm_blocked.json"  # in _nlm_staged\: why the last sync could not go ahead (read by readiness)


def nlm(*args, timeout=900):
    """Run nlm; return (returncode, stdout, stderr). Never raises on non-zero."""
    try:
        p = subprocess.run(["nlm", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "nlm not found on PATH"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s: nlm {' '.join(args[:3])}"


def jload(s):
    s = s.strip()
    i = min([x for x in (s.find("["), s.find("{")) if x >= 0], default=-1)
    try:
        return json.loads(s[i:]) if i >= 0 else None
    except ValueError:
        return None


def read_index():
    rows = {}
    if INDEX.is_file():
        for l in INDEX.read_text(encoding="utf-8").splitlines():
            c = [x.strip() for x in l.strip().strip("|").split("|")]
            if len(c) >= 4 and c[0] and c[0] not in ("ticker", "---") and not set(c[0]) <= {"-"}:
                rows[c[0].upper()] = c
    return rows


def write_index(ticker, nid, files):
    rows = read_index()
    rows[ticker] = [ticker, nid, str(files), date.today().isoformat()]
    lines = ["# notebooks-index", "", "| ticker | notebook id | files | date |", "|---|---|---|---|"]
    lines += ["| " + " | ".join(r[:4]) + " |" for _, r in sorted(rows.items())]
    INDEX.write_text("\n".join(lines) + "\n", encoding="utf-8")


def find_notebook(ticker, forced):
    """-> (id or None, note). Raises SystemExit on ambiguity."""
    if forced:
        return forced, "given with --notebook-id"
    idx = read_index().get(ticker)
    if idx:
        return idx[1], "from notebooks-index.md"
    rc, out, err = nlm("notebook", "list", "--json")
    data = jload(out)
    if rc != 0 or not isinstance(data, list):
        sys.exit(f"cannot list notebooks (rc={rc}): {(err or out).strip()[:300]}\nOwner: run `nlm login`.")
    hit = [n for n in data if (n.get("title") or "") == ticker]
    if len(hit) > 1:
        sys.exit(f"{len(hit)} notebooks are named exactly {ticker}: {[h['id'] for h in hit]}. Ask the owner which one; pass --notebook-id.")
    return (hit[0]["id"], "found by exact title") if hit else (None, "none named exactly " + ticker)


def save_block(sdir, block):
    """Remember locally (in _nlm_staged\\nlm_blocked.json) why the last sync could not go ahead, so readiness can say
    it in plain words. block=None -> not blocked any more. Local note only; NotebookLM is not touched."""
    data = {"blocked": bool(block), "checked": datetime.now().isoformat(timespec="seconds"), **(block or {})}
    (sdir / BLOCK_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def read_block(sdir):
    f = sdir / BLOCK_FILE
    try:
        d = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except ValueError:
        return None
    return d if d.get("blocked") else None


def explain_block(t, b, foreign=()):
    """Plain-language message: what happened, and the owner's choices. Nothing is ever deleted by this script."""
    nid = b.get("notebook_id") or "?"
    eg = f" (e.g. {', '.join(list(foreign)[:2])})" if foreign else ""
    lines = ["", "REFUSED - owner decision needed. Nothing was uploaded and nothing was changed in NotebookLM.", ""]
    if b["reason"] == "over_limit" and b.get("ours"):
        lines += [f"What happened: this bot's own notebook for {t} ({nid[:8]}...) already has {b['existing']} sources.",
                  f"  Adding {b['to_add']} more would make {b['existing'] + b['to_add']}; NotebookLM allows at most {b['limit']}.",
                  "",
                  "Your choice (this bot never deletes sources):",
                  f"  - delete at least {b['existing'] + b['to_add'] - b['limit']} old sources in NotebookLM yourself, then run:",
                  f"      python -X utf8 scripts/nlm_update.py {t} --apply"]
        return "\n".join(lines)
    lines += [f"What happened: NotebookLM already has a notebook named exactly \"{t}\" ({nid[:8]}...),",
              f"  but this bot did not make it. It holds {b['existing']} sources the bot did not add{eg}."]
    if b["reason"] == "over_limit":
        lines += [f"  The bot wants to add {b['to_add']} sources -> {b['existing'] + b['to_add']} total; "
                  f"NotebookLM allows at most {b['limit']} per notebook."]
    else:
        lines += [f"  The bot does not add to a notebook it did not make unless you say so."]
    lines += ["",
              "Your choice (this bot never deletes sources):",
              f"  A) Keep that notebook as it is, and let the bot make a new clean one:",
              f"       rename it in NotebookLM (e.g. \"{t} old\"), then run:",
              f"       python -X utf8 scripts/nlm_update.py {t} --apply"]
    if b["reason"] == "over_limit":
        lines += [f"  B) Put the bot's sources into that notebook:",
                  f"       delete at least {b['existing'] + b['to_add'] - b['limit']} sources there yourself, then run:",
                  f"       python -X utf8 scripts/nlm_sync.py {t} --apply --allow-nonempty"]
    else:
        lines += [f"  B) Add the bot's sources to that notebook as well:",
                  f"       python -X utf8 scripts/nlm_sync.py {t} --apply --allow-nonempty"]
    return "\n".join(lines)


def list_sources(nid):
    rc, out, err = nlm("source", "list", nid, "--json")
    data = jload(out)
    if rc != 0 or not isinstance(data, list):
        return None, (err or out).strip()[:500]
    return data, ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticker")
    ap.add_argument("--market", default="TH")
    ap.add_argument("--apply", action="store_true", help="actually create/upload (default: dry run)")
    ap.add_argument("--notebook-id")
    ap.add_argument("--allow-nonempty", action="store_true", help="owner OK to add to a notebook that already has sources")
    a = ap.parse_args()
    t = a.ticker.upper()
    tdir = ticker_dir(t, a.market)
    sdir = tdir / "_nlm_staged"
    man_f = sdir / "manifest.json"
    if not man_f.is_file():
        sys.exit(f"no staged manifest: run nlm_packer.py {t} --apply first")
    man = json.loads(man_f.read_text(encoding="utf-8"))
    planned = man["sources"]
    bad = [f for s in planned for f in s["files"] if not f.startswith(("filings/", "transcripts/"))]
    if bad:
        sys.exit(f"REFUSED: manifest lists non-filings/transcripts content: {bad[:3]}")
    if len(planned) > 50:
        sys.exit(f"{len(planned)} sources > NotebookLM limit 50")
    for s in planned:
        if not (sdir / s["name"]).is_file():
            sys.exit(f"staged file missing: {s['name']} - re-run the packer")

    nid, note = find_notebook(t, a.notebook_id)
    existing, err = (list_sources(nid) if nid else ([], ""))
    if existing is None:
        sys.exit(f"cannot list sources of {nid}: {err}")
    titles = {e.get("title") for e in existing}
    todo = [s for s in planned if s["name"] not in titles]
    # stale = a source with this exact title is already in the notebook, but this content was never uploaded (the
    # staged pack was rebuilt, e.g. a new quarter was added). The title check skips it, and we never delete sources.
    stale = [s for s in planned if s["name"] in titles and nid
             and not registry.find(source_key=f"nlm:{nid}:{s['sha256']}")]
    # lake newer than the staged pack (a file arrived after the packer ran)?
    unstaged = []
    try:
        import nlm_packer
        final, _skipped, _w = nlm_packer.build(tdir, t)
        had = {f for s in planned for f in s["files"]}
        unstaged = sorted(f"{i['layer']}/{i['file']}" for s in final for i in s["items"] if f"{i['layer']}/{i['file']}" not in had)
    except Exception as e:
        print(f"  (freshness check skipped: {e})")

    print(f"== nlm_sync {t} | {'APPLY' if a.apply else 'DRY RUN'}")
    print(f"notebook: {nid or '(would be created, title exactly ' + t + ')'}  [{note}]")
    print(f"already in notebook: {len(existing)} sources; staged plan: {len(planned)}; to upload: {len(todo)}; "
          f"after upload total: {len(existing) + len(todo)} (limit 50)")
    foreign = [e.get("title") for e in existing if e.get("title") not in {s['name'] for s in planned}]
    if foreign:
        print(f"  NOTE: {len(foreign)} existing sources are not from this packer (left untouched, never deleted), e.g. {foreign[:3]}")
    for s in todo:
        print(f"  + {s['name']:<42} est_words={s['est_words']:>8,}  files={len(s['files'])}")
    if unstaged:
        print(f"  !! LAKE NEWER THAN STAGED PACK: {len(unstaged)} file(s) not staged: {unstaged[:5]}"
              f"{' ...' if len(unstaged) > 5 else ''}\n     -> run: nlm_packer.py {t} --apply --rebuild, then this script again.")
    for s in stale:
        print(f"  !! STALE IN NOTEBOOK: '{s['name']}' exists with OLD content (this version was never uploaded). "
              f"Owner: delete that source in NotebookLM (this script never deletes), or ask for a separate delta source.")
    ours = note == "from notebooks-index.md"
    over = len(existing) + len(todo) - LIMIT
    if over > 0:
        block = {"reason": "over_limit", "notebook_id": nid, "found": note, "ours": ours,
                 "existing": len(existing), "foreign": len(foreign), "to_add": len(todo), "limit": LIMIT}
        save_block(sdir, block)
        sys.exit(explain_block(t, block, foreign))
    # a notebook in notebooks-index.md was made by this bot: adding to it is the normal case
    if existing and not ours and not a.allow_nonempty:
        block = {"reason": "not_ours", "notebook_id": nid, "found": note, "ours": ours,
                 "existing": len(existing), "foreign": len(foreign), "to_add": len(todo), "limit": LIMIT}
        save_block(sdir, block)
        if a.apply:
            sys.exit(explain_block(t, block, foreign))
        print(explain_block(t, block, foreign))
        print("\ndry run only - nothing uploaded.")
        return
    save_block(sdir, None)
    if not a.apply:
        print("dry run only - nothing uploaded. Needs the owner's OK, then --apply.")
        return

    status = {"ticker": t, "notebook_id": nid, "started": datetime.now().isoformat(timespec="seconds"),
              "planned": len(planned), "uploaded": [], "errors": []}
    with Receipt("nlm_sync", target=t) as r:
        if not nid:
            rc, out, err = nlm("notebook", "create", t, "--json")
            d = jload(out)
            nid = (d.get("id") if isinstance(d, dict) else None) or (UUID.search(out) or [None])[0]
            if rc != 0 or not nid:
                status["errors"].append({"step": "create", "rc": rc, "stdout": out[-500:], "stderr": err[-500:]})
                r.fail(f"notebook create failed rc={rc}: {(err or out).strip()[:200]}")
                status["notebook_id"] = None
            else:
                status["notebook_id"] = nid
                titles = set()
        if nid:
            for s in planned:
                r.fetched()
                f = sdir / s["name"]
                key = f"nlm:{nid}:{s['sha256']}"
                if s["name"] in titles or registry.find(source_key=key):
                    r.duplicate(); continue
                rc, out, err = nlm("source", "add", nid, "--file", str(f), "--title", s["name"], "--wait", "--json")
                if rc != 0:
                    status["errors"].append({"file": s["name"], "rc": rc, "stdout": out[-500:], "stderr": err[-500:]})
                    r.fail(f"{s['name']}: rc={rc} {(err or out).strip()[:160]}")
                    continue
                r.new(); status["uploaded"].append(s["name"])
            # verify: planned vs what the notebook actually lists
            now, err = list_sources(nid)
            if now is None:
                r.fail(f"verification list failed: {err}")
            else:
                got = {e.get("title"): e for e in now}
                for s in planned:
                    e = got.get(s["name"])
                    ok = e is not None and e.get("status") in READY
                    r.verify_true(ok, f"not verified in notebook: {s['name']} (found={e is not None}, status={e.get('status') if e else None})")
                    if ok:
                        registry.register(f"nlm:{nid}:{s['sha256']}", sdir / s["name"], "nlm_source", t, sha=s["sha256"])
                status["verified"] = sum(1 for s in planned if got.get(s["name"]) and got[s["name"]].get("status") in READY)
                status["notebook_total_sources"] = len(now)
                write_index(t, nid, status["verified"])
        status["planned_equals_verified"] = status.get("verified") == len(planned)
        status["finished"] = datetime.now().isoformat(timespec="seconds")
        (tdir / "nlm_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
        r.verify_file(tdir / "nlm_status.json")
    print(f"planned {len(planned)} | verified {status.get('verified', 0)} | milestone planned==verified: {status['planned_equals_verified']}")
    if stale or unstaged:
        print(f"!! NOT up to date with the lake: {len(stale)} stale source(s), {len(unstaged)} unstaged file(s) - see above.")


if __name__ == "__main__":
    main()
