"""nlm_packer: stage ONE ticker's filings\\ + transcripts\\ for NotebookLM upload (Phase 4a).

    python -X utf8 nlm_packer.py CPALL            # dry run: prints plan, writes logs\\nlm_plan_CPALL.csv only
    python -X utf8 nlm_packer.py CPALL --apply    # writes <T>\\_nlm_staged\\*.txt + manifest.json

Rules (AGENTS.md / PHASE4_HANDOFF.md):
- Reads ONLY filings\\ and transcripts\\ (never references\\, never _analysis). Prefers .txt twins; .md only for
  Oppday / IR / AGM / webcast (VIDEO, INTERVIEW). Company voice named without a period gets the BE year of its date.
- Output is generated + rebuildable. Never overwrites a source document. An existing staged file is left alone
  when identical; if it differs the run stops unless --rebuild (which only replaces files listed in the old manifest).
- Page markers `<!-- page N -->` become `=== [SOURCE: <original file> | Page N] ===` so citations carry file + page.
- Whitespace "words" badly undercount Thai, so size = max(whitespace words, characters / CHARS_PER_WORD).
  A single file above MAX_WORDS is split in 3 parts at page boundaries (report order: Business & Risk /
  MD&A & Governance / Financials & Notes - equal thirds by size, NOT detected headings).
- Small files are merged by category + Buddhist year; neighbouring years merge while <= MERGE_TARGET.
- FS / MD&A: the Thai text is staged; an English twin (subtype 'en', or under 20% Thai letters - even when it is
  named _v2) is left out unless it is the only text for that period.
"""
import argparse, csv, hashlib, json, re, sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LOG_DIR, ticker_dir, audit          # noqa: E402
from receipt import Receipt                              # noqa: E402

MAX_WORDS = 350_000        # hard cap per staged source (handoff)
MERGE_TARGET = 120_000     # soft target when merging neighbouring years
CHARS_PER_WORD = 5         # Thai has no spaces -> estimate from characters
PART_NAMES = ["part1of3_business-risk", "part2of3_mda-governance", "part3of3_financials-notes"]
LAYERS = ("filings", "transcripts")
NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_([A-Za-z0-9-]+?)_(Q[1-4]-25\d\d|FY-25\d\d|25\d\d)(?:_(?!v\d+$)(.+?))?(?:_v(\d+))?$")
# company-voice types whose names carry no period (2015-01-27_IR_ThaiCorporateDay2015): period = BE year of the date
NAME_NOPERIOD = re.compile(r"^(\d{4}-\d{2}-\d{2})_([A-Za-z0-9-]+?)(?:_(?!v\d+$)(.+?))?(?:_v(\d+))?$")
PAGE_RE = re.compile(r"<!--\s*page\s+(\d+)\s*-->")
# 2026-11-20 (owner): AGM / IR / webcast (VIDEO or INTERVIEW where management speaks, routed to transcripts\) / JUMP+
# are company voice and packed; CV (company visit) moved to references\cv\ and is no longer packed.
CATEGORY = {"FS": "FS", "MDA": "MDA", "One-Report": "One-Report", "Oppday": "Oppday", "JUMP-plus": "JUMP-plus",
            "IR": "IR", "AGM": "AGM", "VIDEO": "Webcast", "INTERVIEW": "Webcast"}
CAT_ORDER = ("FS", "MDA", "One-Report", "Oppday", "JUMP-plus", "IR", "AGM", "Webcast")
PERIODLESS = {"IR", "AGM", "VIDEO", "INTERVIEW"}            # may be named without a period
MD_TEXT = {"Oppday", "IR", "AGM", "VIDEO", "INTERVIEW"}       # a .md file of these types is the text itself
# 2026-11-21 (owner): IR is packed like the merged Oppday transcripts - the FIRST pack puts every IR file in ONE source
# (cap below = NotebookLM's 500K words per source); each later update adds ONE source <T>_IR_update_<date>.txt with
# only the IR files not packed yet. manifest.json lists every file per source plus when it was added, so nothing is
# packed twice. Keeps a long IR history (TASCO: 100+ decks) from eating the 50-source limit.
# 2026-11-27 (owner, TMW): AGM minutes too - every AGM paper in ONE source, later ones in <T>_AGM_update_<date>.txt
SINGLE_SOURCE = {"IR": 500_000, "AGM": 500_000}
SUBDIRS = {}
# One-Report variants left out by default: same report in another language / ESG or structure extract
SKIP_SUBTYPES = {"en", "esg", "esg-en", "structure", "structure-en"}
# FS / MD&A English twins (subtype or text language) are left out when the Thai one exists: see drop_english_twins
EN_SUBTYPES = {"en", "eng", "english"}
THAI = re.compile(r"[฀-๿]")
LETTER = re.compile(r"[A-Za-z฀-๿]")


def est_words(text):
    return max(len(text.split()), len(text) // CHARS_PER_WORD)


def parse(path):
    m = NAME_RE.match(path.stem)
    if m:
        d, typ, period, sub, ver = m.groups()
    else:
        m = NAME_NOPERIOD.match(path.stem)
        if not m or m.group(2) not in PERIODLESS:
            return None
        d, typ, sub, ver = m.groups()
        period = str(int(d[:4]) + 543)
    year = int(re.search(r"25\d\d", period).group())
    return {"date": d, "type": typ, "period": period, "subtype": sub or "", "version": int(ver or 1), "year": year}


def original_of(txt_path):
    """Name of the original document this text is the twin of (pdf/docx/xlsx), else the text file itself."""
    for ext in (".pdf", ".docx", ".xlsx", ".doc", ".xls"):
        o = txt_path.with_suffix(ext)
        if o.exists():
            return o.name
    return txt_path.name


def collect(tdir):
    """Return (candidates, skipped[(file, reason)])."""
    cands, skipped = [], []
    for layer in LAYERS:
        folder = tdir / layer
        if not folder.is_dir():
            continue
        files = sorted(folder.iterdir()) + [q for sd in SUBDIRS.get(layer, ()) if (folder / sd).is_dir()
                                             for q in sorted((folder / sd).iterdir())]
        for p in files:
            if not p.is_file() or p.name.endswith((".link.md", ".card.md")):
                continue
            info = parse(p)
            if info is None:
                if p.suffix in (".txt", ".md"):
                    skipped.append((f"{layer}/{p.name}", "off-standard name -> needs_decision (not guessed)"))
                continue
            if info["type"] not in CATEGORY:
                skipped.append((f"{layer}/{p.name}", f"TYPE {info['type']} not staged"))
                continue
            is_text = p.suffix == ".txt" or (p.suffix == ".md" and info["type"] in MD_TEXT)
            if not is_text:
                if p.suffix in (".pdf", ".docx", ".xlsx") and not p.with_suffix(".txt").exists():
                    skipped.append((f"{layer}/{p.name}", "no .txt twin (pdf text fallback not run)"))
                continue     # originals with a .txt twin are represented by the twin
            if info["subtype"] in SKIP_SUBTYPES and info["type"] == "One-Report":
                info["variant"] = True
            info.update(path=p, layer=p.parent.relative_to(tdir).as_posix(), orig=original_of(p) if p.suffix == ".txt" else p.name)
            cands.append(info)
    return cands, skipped


def is_english(c):
    """English twin of a Thai FS / MD&A: subtype 'en' / '*-en', or a text under 20% Thai letters.
    The bot once named the English MD&A '_v2' when its name clashed with the Thai one (RJH MDA_Q3-2569_v2), so the
    version number alone must not decide; same rule as js_th_hospital lake_adapter.is_english."""
    sub = c["subtype"].lower()
    if sub in EN_SUBTYPES or sub.endswith(("-en", "_en")):      # FS English edition: statements_en (2026-11-26)
        return True
    head = c["path"].read_text(encoding="utf-8", errors="ignore")[:6000]
    letters = len(LETTER.findall(head))
    return letters > 200 and len(THAI.findall(head)) / letters < 0.2


def drop_english_twins(cands, skipped):
    """FS / MD&A: drop an English text when a Thai text covers the same type/period/subtype (any version).
    A period with only an English text keeps it (never lose a period)."""
    def slot(c):
        sub = c["subtype"].lower()
        base = "" if sub in EN_SUBTYPES else (sub[:-3] if sub.endswith(("-en", "_en")) else c["subtype"])
        return (c["type"], c["period"], base, c["layer"])
    eng = [c for c in cands if c["type"] in ("FS", "MDA") and is_english(c)]
    eng_ids = {id(c) for c in eng}
    thai_slots = {slot(c) for c in cands if c["type"] in ("FS", "MDA") and id(c) not in eng_ids}
    drop = {id(c) for c in eng if slot(c) in thai_slots}
    for c in eng:
        if id(c) in drop:
            skipped.append((f"{c['layer']}/{c['path'].name}", "English twin of a Thai filing; Thai staged"))
    return [c for c in cands if id(c) not in drop]


def pick(cands, skipped):
    """Drop English FS / MD&A twins, superseded versions (v2 > v1, later date) and One-Report language/ESG variants."""
    cands = drop_english_twins(cands, skipped)
    best = {}
    for c in cands:
        key = (c["type"], c["period"], c["subtype"], c["layer"])
        # 2026-11-27 (owner, UTP): web-fetched AGM / IR papers share slugs by accident (meeting notice 2022-02 vs
        # minutes 2022-05; invitation vs its _v2 supporting doc) - different documents, so one never supersedes
        # another. Only a .txt / .md twin of the SAME file name collapses. fetch_ir_web already drops same bytes.
        if c["type"] in ("AGM", "IR"):
            key = key + (c["path"].stem,)
        cur = best.get(key)
        if cur is None or (c["version"], c["date"]) > (cur["version"], cur["date"]):
            if cur is not None:
                skipped.append((f"{cur['layer']}/{cur['path'].name}", f"superseded by {c['path'].name}"))
            best[key] = c
        else:
            skipped.append((f"{c['layer']}/{c['path'].name}", f"superseded by {cur['path'].name}"))
    kept = list(best.values())
    # One-Report: per year keep the base (Thai) report; use a variant only if the year has no base
    years_with_base = {c["year"] for c in kept if c["type"] == "One-Report" and not c.get("variant")}
    out = []
    for c in kept:
        if c.get("variant"):
            if c["year"] in years_with_base:
                skipped.append((f"{c['layer']}/{c['path'].name}", "One-Report variant (language/ESG/structure); base report staged"))
                continue
        out.append(c)
    return out


def read_text(c):
    t = c["path"].read_text(encoding="utf-8", errors="replace")
    s = t.lstrip()
    if c["path"].suffix == ".md" and s.startswith("[") and '"timestamp"' in s[:400]:   # raw YouTube JSON (Oppday v1)
        try:
            t = "\n".join(f"[{r.get('timestamp','')}] {r.get('text','')}" for r in json.loads(s))
        except ValueError:
            pass
    return t


def convert_pages(text, orig):
    """<!-- page N --> -> === [SOURCE: orig | Page N] ===. Files with no markers get one header with Page n/a."""
    if PAGE_RE.search(text):
        return PAGE_RE.sub(lambda m: f"=== [SOURCE: {orig} | Page {m.group(1)}] ===", text), True
    return f"=== [SOURCE: {orig} | Page n/a] ===\n{text}", False


def split3(body):
    """Split a body into 3 parts at page-marker (else blank-line) boundaries, equal thirds by length."""
    cut_re = re.compile(r"(?m)^=== \[SOURCE: ") if "=== [SOURCE:" in body else re.compile(r"\n\s*\n")
    cuts = [m.start() for m in cut_re.finditer(body)] or [len(body) // 2]
    parts, last = [], 0
    for i in (1, 2):
        target = len(body) * i // 3
        pos = min((c for c in cuts if c >= max(target, last + 1)), default=None)
        if pos is None or pos >= len(body):
            pos = max(target, last + 1)
        parts.append(body[last:pos])
        last = pos
    parts.append(body[last:])
    return [p for p in parts if p.strip()]


def build(tdir, ticker):
    cands, skipped = collect(tdir)
    kept = pick(cands, skipped)
    kept.sort(key=lambda c: (c["type"], c["year"], c["date"], c["subtype"], c["period"]))
    # sections: (category, year, header_file, orig, text, has_pages, size)
    sections, warnings = [], []
    for c in kept:
        raw = read_text(c)
        body, has_pages = convert_pages(raw, c["orig"])
        if not has_pages:
            warnings.append(f"{c['path'].name}: no page markers -> citations show 'Page n/a'")
        w = est_words(body)
        sections.append({"cat": CATEGORY[c["type"]], "year": c["year"], "period": c["period"], "date": c["date"],
                         "file": c["path"].name, "orig": c["orig"],
                         "layer": c["layer"], "body": body, "est": w, "has_pages": has_pages})
    # unit = (cat, year) group; oversize single file -> 3 parts
    units = []
    for cat in CAT_ORDER:
        years = sorted({s["year"] for s in sections if s["cat"] == cat})
        for y in years:
            group = [s for s in sections if s["cat"] == cat and s["year"] == y]
            units.append({"cat": cat, "years": [y], "items": group, "est": sum(s["est"] for s in group)})
    sources = []
    # merge neighbouring years inside a category while <= MERGE_TARGET; split oversize
    for cat in CAT_ORDER:
        cur = None
        for u in [u for u in units if u["cat"] == cat]:
            if cur and (cat in SINGLE_SOURCE or cur["est"] + u["est"] <= MERGE_TARGET):
                cur["years"] += u["years"]; cur["items"] += u["items"]; cur["est"] += u["est"]
            else:
                if cur:
                    sources.append(cur)
                cur = {"cat": cat, "years": list(u["years"]), "items": list(u["items"]), "est": u["est"]}
        if cur:
            sources.append(cur)
    final = []
    for s in sources:
        ys = f"{s['years'][0]}" if len(s["years"]) == 1 else f"{s['years'][0]}-{s['years'][-1]}"
        base = f"{ticker}_{s['cat']}_{ys}"
        cap = SINGLE_SOURCE.get(s["cat"], MAX_WORDS)
        if s["est"] <= cap:
            final.append({"name": base + ".txt", "cat": s["cat"], "years": ys, "items": s["items"], "part": None})
            continue
        # oversize: pack items in order up to MAX_WORDS; a single oversize item is split in 3
        chunks, cur_items, cur_est = [], [], 0
        def flush():
            nonlocal cur_items, cur_est
            if cur_items:
                chunks.append(cur_items); cur_items, cur_est = [], 0
        for it in s["items"]:
            if it["est"] > cap:
                flush()
                for pi, ptxt in enumerate(split3(it["body"])):
                    chunks.append([{**it, "body": ptxt, "est": est_words(ptxt), "part": PART_NAMES[pi]}])
            elif cur_est + it["est"] > cap:
                flush(); cur_items, cur_est = [it], it["est"]
            else:
                cur_items.append(it); cur_est += it["est"]
        flush()
        for i, ch in enumerate(chunks, 1):
            tag = ch[0].get("part") or f"part{i}of{len(chunks)}"
            final.append({"name": f"{base}_{tag}.txt", "cat": s["cat"], "years": ys, "items": ch, "part": tag})
    return final, skipped, warnings


def render(ticker, src):
    head = [f"# {ticker} | {src['cat']} | fiscal years (BE) {src['years']}" + (f" | {src['part']}" if src["part"] else ""),
            "# Generated by nlm_packer.py from the data lake (Tier 1 filings / Tier 3 transcripts). Rebuildable.",
            "# Contents:"]
    for it in src["items"]:
        head.append(f"#   - {it['layer']}/{it['file']}" + (f"  (original: {it['orig']})" if it["orig"] != it["file"] else ""))
    out = ["\n".join(head), ""]
    for it in src["items"]:
        out.append(f"##### BEGIN FILE: {it['orig']} (text: {it['file']}) #####\n")
        out.append(it["body"].rstrip() + "\n")
    return "\n".join(out)


def delta(tdir, ticker, only, apply):
    """New lake files -> one extra source per (category, period); appended to manifest.json. Nothing existing is changed."""
    man_f = tdir / "_nlm_staged" / "manifest.json"
    if not man_f.is_file():
        sys.exit("no staged manifest yet: run a normal --apply first")
    old = json.loads(man_f.read_text(encoding="utf-8"))
    had = {f for s in old["sources"] for f in s["files"]}
    final, _skipped, _w = build(tdir, ticker)
    packed_cats = {s.get("category") for s in old["sources"]}
    groups = {}
    for s in final:
        for it in s["items"]:
            key = f"{it['layer']}/{it['file']}"
            if key in had or (only and only not in key):
                continue
            if it["cat"] in SINGLE_SOURCE:      # first pack: one source; later: one source per update
                gk = (it["cat"], "update" if it["cat"] in packed_cats else "first")
            else:
                gk = (it["cat"], it["period"])
            groups.setdefault(gk, []).append(it)
    names = {s["name"] for s in old["sources"]}
    sdir = tdir / "_nlm_staged"
    print(f"== nlm_packer --delta {ticker} | {'APPLY' if apply else 'DRY RUN'} | {sum(len(v) for v in groups.values())} new file(s)")
    new_sources = []
    for (cat, period), items in sorted(groups.items()):
        items.sort(key=lambda i: (i.get("date", ""), i["file"]))
        years = period
        if cat in SINGLE_SOURCE:
            ys = sorted({i["year"] for i in items})
            years = f"{ys[0]}" if len(ys) == 1 else f"{ys[0]}-{ys[-1]}"
            stem = f"{ticker}_{cat}_{years}" if period == "first" else f"{ticker}_{cat}_update_{items[-1]['date']}"
            name, v = f"{stem}.txt", 1
            while name in names or (sdir / name).exists():          # same-day update again: new name, never overwrite
                v += 1
                name = f"{stem}_v{v}.txt"
        else:
            name = f"{ticker}_{cat}_{period}.txt"
            if name in names:
                # the staged source of this period holds only the English edition (_en) and the new files are the
                # Thai one: add it beside as <name>_th (owner 2026-11-26, TMW). Nothing staged is changed or removed.
                old_files = next((s["files"] for s in old["sources"] if s["name"] == name), [])
                is_en = lambda f: Path(f).stem.endswith(("_en", "-en"))
                if old_files and all(is_en(f) for f in old_files) and not any(is_en(i["file"]) for i in items):
                    name = f"{ticker}_{cat}_{period}_th.txt"
                if name in names:
                    print(f"  skip {name}: already a source in the manifest")
                    continue
        names.add(name)
        src = {"cat": cat, "years": years, "part": None, "items": items}
        text = render(ticker, src)
        words = est_words(text)
        cap = SINGLE_SOURCE.get(cat, MAX_WORDS)
        if words > cap:
            sys.exit(f"{name} is {words:,} words > {cap:,}; split manually")
        print(f"  + {name:<42} est_words={words:>8,}  files={len(items)}")
        for i in items:
            print(f"      {i['layer']}/{i['file']}")
        new_sources.append({"name": name, "category": cat, "years": years, "part": None, "est_words": words,
                            "added": datetime.now().isoformat(timespec="seconds"),
                            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                            "files": [f"{i['layer']}/{i['file']}" for i in items], "_text": text})
    if not new_sources or not apply:
        print("dry run only." if not apply else "nothing to stage.")
        return
    with Receipt("nlm_packer", target=ticker) as r:
        for s in new_sources:
            dest = sdir / s["name"]
            r.fetched()
            if dest.exists():
                r.fail(f"{dest.name} already exists; not overwritten")
                continue
            dest.write_text(s.pop("_text"), encoding="utf-8", newline="\n")
            r.new()
            r.verify_true(hashlib.sha256(dest.read_bytes()).hexdigest() == s["sha256"], f"hash mismatch {dest.name}")
            old["sources"].append(s)
        old["generated"] = datetime.now().isoformat(timespec="seconds")
        man_f.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
        r.verify_file(man_f)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticker")
    ap.add_argument("--market", default="TH")
    ap.add_argument("--apply", action="store_true", help="write _nlm_staged (default: dry run)")
    ap.add_argument("--rebuild", action="store_true", help="replace staged files listed in the old manifest")
    ap.add_argument("--delta", action="store_true",
                    help="stage ONLY lake files not in the manifest as separate new source(s) <T>_<cat>_<period>.txt, appended to "
                         "the manifest; existing staged sources are never touched (use with --only to pick files)")
    ap.add_argument("--only", help="with --delta: keep only files whose lake path contains this text, e.g. 2026-11-12")
    a = ap.parse_args()
    t = a.ticker.upper()
    tdir = ticker_dir(t, a.market)
    if not tdir.is_dir():
        sys.exit(f"no lake folder for {t}: {tdir}")
    if a.delta:
        return delta(tdir, t, a.only, a.apply)
    final, skipped, warnings = build(tdir, t)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    plan = LOG_DIR / f"nlm_plan_{t}.csv"
    rows = []
    for s in final:
        text = render(t, s)
        s["text"] = text
        s["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        s["est_words"] = est_words(text)
        rows.append([s["name"], s["cat"], s["years"], s["part"] or "", len(s["items"]), s["est_words"], len(text),
                     "; ".join(i["file"] for i in s["items"])])
    with plan.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(["staged_file", "category", "years", "part", "files", "est_words", "chars", "contains"]); w.writerows(rows)

    print(f"== nlm_packer {t}: {len(final)} sources planned (target 12-18) | {'APPLY' if a.apply else 'DRY RUN'}")
    for r in rows:
        print(f"  {r[0]:<42} files={r[4]:>3}  est_words={r[5]:>8,}  chars={r[6]:>10,}")
    print(f"== not staged ({len(skipped)}):")
    for f, why in skipped[:40]:
        print(f"  - {f}: {why}")
    if len(skipped) > 40:
        print(f"  ... {len(skipped) - 40} more (see {plan.name} is sources only; skipped list in manifest on --apply)")
    if warnings:
        print(f"  ! {len(warnings)} files without page markers (citations show 'Page n/a'); first 5: "
              + "; ".join(w.split(':')[0] for w in warnings[:5]))
    print(f"plan: {plan}")
    # freshness: files the lake has now that the last staged manifest did not include (a new filing/transcript arrived)
    _mf = tdir / "_nlm_staged" / "manifest.json"
    if _mf.is_file():
        _old = json.loads(_mf.read_text(encoding="utf-8"))
        _had = {f for s in _old.get("sources", []) for f in s["files"]}
        _now = {f"{i['layer']}/{i['file']}": s["name"] for s in final for i in s["items"]}
        _new = {f: n for f, n in _now.items() if f not in _had}
        if _new:
            print(f"!! STALE: {len(_new)} lake file(s) are not in the staged pack yet - re-run with --apply --rebuild, then nlm_sync:")
            for f, n in sorted(_new.items()):
                print(f"   + {f}  -> {n}")
    if not a.apply:
        print("dry run only - nothing written to the lake. Re-run with --apply to stage.")
        return

    sdir = tdir / "_nlm_staged"
    man_f = sdir / "manifest.json"
    old = json.loads(man_f.read_text(encoding="utf-8")) if man_f.is_file() else {"sources": []}
    owned = {s["name"] for s in old.get("sources", [])}
    sdir.mkdir(exist_ok=True)
    with Receipt("nlm_packer", target=t) as r:
        for s in final:
            dest = sdir / s["name"]
            r.fetched()
            if dest.exists():
                same = hashlib.sha256(dest.read_bytes()).hexdigest() == s["sha256"]
                if same:
                    r.duplicate(); r.verify_file(dest); continue
                if not (a.rebuild and s["name"] in owned):
                    r.fail(f"{dest.name} exists with different content; use --rebuild (only files from the previous manifest are replaced)")
                    continue
            dest.write_text(s["text"], encoding="utf-8", newline="\n")
            r.new()
            r.verify_true(dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == s["sha256"], f"hash mismatch {dest.name}")
        manifest = {"ticker": t, "generated": datetime.now().isoformat(timespec="seconds"),
                    "max_words": MAX_WORDS, "chars_per_word": CHARS_PER_WORD,
                    "sources": [{"name": s["name"], "category": s["cat"], "years": s["years"], "part": s["part"],
                                 "est_words": s["est_words"], "sha256": s["sha256"],
                                 "files": [f"{i['layer']}/{i['file']}" for i in s["items"]]} for s in final],
                    "skipped": [{"file": f, "reason": why} for f, why in skipped], "warnings": warnings}
        man_f.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        r.verify_file(man_f)


if __name__ == "__main__":
    main()
