#!/usr/bin/env python3
"""fetch_broker.py - broker / research papers into the data lake. Replaces C:/ai/script/fetch_paper (owner 2026-11-16).

    python -X utf8 fetch_broker.py --step backfill pack export            # the queue: holdlist + watchlist, blacklist out
    python -X utf8 fetch_broker.py --step backfill --ticker BH --dry-run  # what would be copied; nothing is written
    python -X utf8 fetch_broker.py --step pack export --ticker BH
    python -X utf8 fetch_broker.py --step consensus pack export          # daily: new papers for the queue
    python -X utf8 fetch_broker.py --step sector --dry-run               # sector papers that would be fetched
    python -X utf8 fetch_broker.py --import-db <old broker_research.db>   # once: IAA consensus history from fetch_paper

Steps:
  backfill  papers fetch_paper already downloaded (<thstock_dir>/<T>/paper/*.pdf) -> lake, once per file
  email     Gmail (Bualuang, Yuanta) + Outlook (Kasikorn) research emails (broker_email.py, ks_outlook.ps1); an email
            is trashed only when all its papers for known stocks are safe in the lake (--no-delete: never)
  consensus Settrade IAA (rating / TP history -> DB) + linked papers + FSSIA / ASPS / PI / Yuanta / Settrade CMS
            portals, last --since-days (30) days; each URL fetched once (registry), politely (broker_portals.py)
  sector    Settrade business-analysis papers -> <lake>/etc/sectors/<SubSector>/ (same naming / twin / card rules)
  tisco     Tisco e-Research PDFs (sign-in needed; downloaded via tisco_db.py's receiver, recorded in data/tisco.db
            so none is fetched twice) -> references/ of the stocks in --tisco-scope (default holdlist, or --ticker);
            then every local inbox PDF moves to the archive on G: (config tisco_archive_dir) to save disk
  pack      rebuild every card made by an older broker_card.CARD_VERSION (text comes from the DB, not the PDF)
  export    references/broker_research.md per ticker (no TP / rating) + data/broker_digest.md (owner only)

Every paper becomes, in <lake>/TH/<T>/references/ (names from naming.make_name, TYPE BROKER):
  <date>_BROKER_<BRK>_<slug>.pdf       the original, create-only, sha256-verified after the copy
  <date>_BROKER_<BRK>_<slug>.txt       text twin with <!-- page N --> markers, create-only
  <date>_BROKER_<BRK>_<slug>.card.md   reading card - derived, rewritten when the card format improves
A paper the Thstock migration left as <base>.pdf.link.md keeps that base name, so the PDF lands beside its pointer.
Duplicates (same bytes, or the same text under another file name) are skipped: registry.db + broker_research.db.
"""
import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import broker_card as C
import broker_db as brdb
import broker_export as X
import broker_email as E
import broker_portals as P
import naming
import registry
from common import CFG, DATA_DIR, LAKE, SECTORS_DIR, queue, ticker_dir
from receipt import Receipt

KIND = "BROKER"
STEPS = ("backfill", "email", "consensus", "sector", "tisco", "pack", "export")
brdb.EXTRACT_VERSION = C.CARD_VERSION          # the DB column extract_version records the card version
# broker names broker_card.meta() returns -> the short code used in file names (others are upper-cased as they are)
CODES = {"Bualuang": "BLS", "Yuanta": "YUANTA", "Krungsri": "KSS", "Thanachart": "TNS", "InnovestX": "INVX",
         "Maybank": "MST", "SCB EIC": "SCBEIC"}
CARD_NOTE = ("<!-- SECOND SOURCE (tier 2) broker/research paper. Context and cross-check only; target prices and "
             "ratings are not used.\n     {date} | {broker} | {kind} | {ticker} | full text: {txt} -->\n# {title}\n\n")


# ---------------------------------------------------------------- naming
def split_stem(stem):
    """(date or None, broker code or None, rest) from a fetch_paper file name - the same reading as migrate_thstock.py,
    so a backfilled PDF gets the name its pointer file already has."""
    m = re.match(r"(20\d{6})_([A-Za-z]+)_(.*)", stem)
    m2 = re.match(r"([A-Z]+)_[A-Z0-9&-]+_(20\d{6})_(.*)", stem)        # BLS_PR9_20261019_x: tickers may have digits
    m3 = re.match(r"(\d{6})_(.*)", stem)
    m0 = re.match(r"(20\d{6})(?=[A-Za-z])(.*)", stem)
    ymd = lambda s: f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if m:
        return ymd(m.group(1)), m.group(2), m.group(3)
    if m2:
        return ymd(m2.group(2)), m2.group(1), m2.group(3)
    if m0:
        return ymd(m0.group(1)), None, m0.group(2)
    md = re.match(r"(20\d{6})-(.*)", stem)                    # 20260511-RJH-by-ASPS-EN
    if md:
        by = re.search(r"(?:^|-)by-([A-Z]{2,10})(?:-|$)", md.group(2))
        return ymd(md.group(1)), (by.group(1).upper() if by else None), md.group(2)
    if m3:
        return f"20{m3.group(1)[:2]}-{m3.group(1)[2:4]}-{m3.group(1)[4:]}", None, m3.group(2)
    mm = re.match(r"([A-Z]+)_(.*)", stem)
    if mm:                                     # KS_RJH_316009 -> code KS, rest RJH_316009 (never BROKER_KS_KS_...)
        return None, mm.group(1), mm.group(2)
    by = re.search(r"[-_ ]by[-_ ]([A-Z]{2,10})(?:[-_ ]|$)", stem)
    return None, (by.group(1).upper() if by else None), stem


def broker_code(code, ticker, text_broker):
    if code and code.upper() != ticker.upper():
        return code.upper()
    if text_broker:
        return CODES.get(text_broker, text_broker.replace(" ", "").upper())
    return "UNK"


def link_bases(refs):
    """sha256 -> base name, from the migration's <base>.pdf.link.md pointer files."""
    out = {}
    for f in refs.glob("*.pdf.link.md") if refs.is_dir() else []:
        m = re.search(r"^sha256:\s*([0-9a-f]{64})", f.read_text(encoding="utf-8", errors="replace"), re.M)
        if m:
            out[m.group(1)] = f.name[: -len(".pdf.link.md")]
    return out


def free_base(refs, base, sha):
    """(name, already_there): base, or base_v2/_v3... when another file holds that name; already_there=True when
    this very file (same sha256) is in the folder under that name."""
    for k in range(1, 50):
        b = base if k == 1 else f"{base}_v{k}"
        pdf = refs / (b + ".pdf")
        if not pdf.exists():
            return b, False
        if registry.sha256_of(pdf) == sha:
            return b, True
    raise RuntimeError(f"no free name for {base}")


# ---------------------------------------------------------------- writing
def _create(path, data: bytes):
    """Create-only write: never replaces an existing file."""
    with open(path, "xb") as f:
        f.write(data)


def _copy_new(src, dst):
    with open(src, "rb") as fi, open(dst, "xb") as fo:
        shutil.copyfileobj(fi, fo, 1 << 20)


def twin_text(pages):
    return "\n".join(f"<!-- page {i} -->\n{p.strip()}\n" for i, p in enumerate(pages, 1))


def write_card(refs, base, e):
    head = CARD_NOTE.format(date=e["date"] + (" (date read from page 1)" if e["date_from"] == "text" else ""),
                            broker=e["broker"], kind=e["kind"], ticker=e["ticker"], txt=base + ".txt", title=e["title"])
    (refs / (base + ".card.md")).write_text(head + e["card"] + "\n", encoding="utf-8")


def ocr_scan(src, pages, log=print):
    """Scanned paper -> (OCR pages, 'ocr'), or the given pages and 'none' when Tesseract is missing / finds no text.
    Older scans in the lake are done by ocr_lake.py."""
    import ocr_lake
    cmd, langs, msg = ocr_lake.ocr_status()
    if not cmd:
        log(f"  [ocr] {Path(src).name}: scanned PDF, no OCR ({msg}); run ocr_lake.py after installing it")
        return pages, "none"
    try:
        out = ocr_lake.ocr_pdf(src, cmd, langs)
    except Exception as e:
        log(f"  [ocr] {Path(src).name}: OCR failed: {e}")
        return pages, "none"
    return (out, "ocr") if sum(len(p.strip()) for p in out) >= 20 else (pages, "none")


TOUCHED = set()                 # stocks publish() wrote for in this process (email can reach stocks beyond --ticker)


def publish(conn, src, ticker, *, stem=None, source_url=None, manual=None, links=None, dry=False, r=None, log=print,
            source_date=None, sector=False, broker=None):
    """One PDF -> <lake>/TH/<T>/references/ (or, sector=True, <lake>/etc/sectors/<ticker = sector folder>/).
    Returns (status, name): new | duplicate | scan | dry.
    Date order: manual (paper_dates.txt) > file name > source_date (the portal's publish date, e.g. Settrade)
    > page-1 text > file date. broker: the code to use in the name when the caller knows it (sector houses)."""
    src = Path(src)
    if re.search(r"JUMP(?:\+|%2B|-)?_?Plan|Progress_Update", stem or src.stem, re.I):
        return "not-broker", "company JUMP+ document (fetch_set --with-jump-plus files it under transcripts)"
    t = ticker if sector else ticker.upper()
    if not dry and not sector:
        TOUCHED.add(t)          # index refreshed for these at the end of main()
    stem = stem or src.stem
    refs = (SECTORS_DIR / t) if sector else ticker_dir(t) / "references"
    owner = f"SECTOR:{t}" if sector else t
    sha = registry.sha256_of(src)
    key = f"file:{sha}|{owner}"
    hit = registry.find(source_key=key)
    if hit and str(hit[1]).lower().endswith(".pdf") and Path(hit[1]).is_file():
        return "duplicate", Path(hit[1]).name
    pages, how = C.pages_of(str(src))
    if how == "none":                                  # image-only scan: OCR when Tesseract is installed
        pages, how = ocr_scan(src, pages, log)
    clean_pages = [C.clean(p) for p in pages]
    full = "\n".join(pages)
    text_sig = hashlib.md5(re.sub(r"\s+", "", full).encode("utf-8")).hexdigest() if how != "none" else None
    if text_sig and sector:
        row = conn.execute("SELECT file_name FROM research_papers WHERE folder_label=? AND text_sig=? AND status='ok'",
                           (f"sectors/{t}", text_sig)).fetchone()
        if row:
            return "duplicate", row[0]
    elif text_sig:
        row = conn.execute("SELECT p.file_name FROM research_papers p JOIN paper_tickers pt ON pt.paper_id=p.paper_id "
                           "WHERE pt.ticker=? AND p.text_sig=? AND p.status='ok'", (t, text_sig)).fetchone()
        if row:
            return "duplicate", row[0]
    m = C.meta(src.name, C.clean(full), manual)
    d, code, rest = split_stem(stem)
    pdate, date_from = m["date"], m["date_from"]
    if P.iso_date(source_date) and date_from in (None, "text"):
        pdate, date_from = P.iso_date(source_date), "source"
    if not pdate:
        pdate, date_from = (d, "name") if d else (date.fromtimestamp(src.stat().st_mtime).isoformat(), "file")
    brk = re.sub(r"[^A-Za-z0-9]+", "", broker).upper() if broker else broker_code(code, t, m["broker"])
    rest = X.clean_title(rest) if X.RE_CLEAN_TITLE.search(rest) else rest     # no "MaintainBUYTPTHB220" in names
    link = (links or {}).get(sha)
    if link and X.RE_CLEAN_TITLE.search(link):
        link = None                          # a migrated pointer name that carries a rating / TP is not reused
    base = link or naming.make_name(pdate, KIND, slug=f"{brk}_{rest}"[:60])
    if dry:
        return "dry", base + ".pdf"
    refs.mkdir(parents=True, exist_ok=True)
    base, already = free_base(refs, base, sha)
    pdf = refs / (base + ".pdf")
    if not already:                                    # already=True: in the lake, only registry / DB did not know
        _copy_new(src, pdf)
        if registry.sha256_of(pdf) != sha:
            raise RuntimeError(f"copy of {src.name} does not match its sha256")
    status = "ok" if how != "none" else "scan"
    card = C.card_text(pages) if status == "ok" else None
    if status == "ok":
        twin = refs / (base + ".txt")
        if not twin.exists():
            head = ""
            if how == "ocr":
                import ocr_lake
                head = ocr_lake.NOTE["pdf-scan"].format(name=pdf.name, langs="tha+eng",
                                                        day=date.today().isoformat()) + "\n"
            _create(twin, (head + twin_text(clean_pages)).encode("utf-8"))
        kind = (m["kind"] or "paper") + (" · text by OCR" if how == "ocr" else "")
        e = {"date": pdate, "date_from": date_from, "broker": brk, "kind": kind, "ticker": t,
             "title": m["title"], "card": card}
        write_card(refs, base, e)
    registry.register(key, pdf, KIND, owner, sha)
    brdb.upsert_paper(conn, {
        "file_hash": f"{sha}|{owner}", "text_sig": text_sig, "file_name": pdf.name,     # one row per stock / sector
        "rel_path": pdf.relative_to(LAKE).as_posix(),
        "folder_label": f"sectors/{t}" if sector else f"{t}/references", "scope": "sector" if sector else "ticker",
        "tickers": [] if sector else [t], "broker": brk, "publish_date": pdate, "date_source": date_from, "report_type": m["kind"],
        "title": m["title"], "lang": C.detect_lang("".join(clean_pages)), "source_url": source_url, "status": status,
        "text_from": how, "n_pages": len(pages), "n_chars": len(full.strip()), "card_text": card,
    }, clean_pages if clean_pages else [""])
    if r is not None:
        r.verify_file(pdf)
        if status == "ok":
            r.verify_file(refs / (base + ".txt"))
    if already:
        return "indexed", pdf.name
    return ("new" if status == "ok" else "scan"), pdf.name


# ---------------------------------------------------------------- steps
def thstock_paper_dir(t):
    root = Path(CFG["thstock_dir"])
    for cand in (t, t.upper(), t.lower()):
        p = root / cand / "paper"
        if p.is_dir():
            return p
    return None


def backfill(conn, t, dry=False, limit=None, actor="CLI_MANUAL", log=print):
    src_dir = thstock_paper_dir(t)
    if src_dir is None:
        log(f"{t}: no Thstock paper folder - nothing to backfill")
        return
    manual = C.manual_dates(str(src_dir))
    catalog = {}
    cat = src_dir / "consensus_catalog.json"
    if cat.is_file():
        try:
            catalog = {i["filename"]: i for i in json.loads(cat.read_text(encoding="utf-8")) if i.get("filename")}
        except Exception:
            catalog = {}
    links = link_bases(ticker_dir(t) / "references")
    # originals before browser copies ("x (1).pdf"), so the original's name wins when both hold the same paper
    pdfs = sorted(src_dir.glob("*.pdf"), key=lambda p: (bool(re.search(r" \(\d+\)$", p.stem)), p.name))
    pdfs = pdfs[:limit] if limit else pdfs
    with Receipt("fetch_broker backfill" + (" dry-run" if dry else ""), target=t, actor=actor) as r:
        for f in pdfs:
            r.fetched()
            st = f.stat()
            seen_key = f"thstock:{t}/{f.name}|{st.st_size}|{int(st.st_mtime)}"
            if not dry and registry.find(source_key=seen_key):
                r.duplicate()
                continue
            try:
                item = catalog.get(f.name) or {}
                status, name = publish(conn, f, t, manual=manual.get(f.stem.lower()), links=links, dry=dry, r=r,
                                       source_url=item.get("file_url"), source_date=item.get("publish_date"))
            except Exception as ex:
                r.fail(f"{f.name}: {type(ex).__name__}: {ex}")
                continue
            if status in ("new", "scan", "indexed"):
                r.new()
            elif status == "duplicate":
                r.duplicate()
            log(f"   {status:9} {f.name}  ->  {name}")
            if not dry:
                _mark_seen(seen_key, f, t)


STAGING = DATA_DIR / "staging" / "broker"


def _fetch_and_publish(conn, r, it, owner, *, sector=False, broker=None, dry=False, log=print):
    """One web paper: skip a URL already handled, download to staging, publish, remember the URL, clean staging."""
    url = it["file_url"]
    url_key = f"url:{registry.norm_url(url)}|{('SECTOR:' + owner) if sector else owner}"
    r.fetched()
    if registry.find(source_key=url_key):
        r.duplicate()
        return
    if dry:
        log(f"   would fetch  {it.get('filename')}  ({it.get('publish_date') or 'no date'})")
        return
    fn = re.sub(r'[\\/*?:"<>|]+', "_", it.get("filename") or url.rstrip("/").split("/")[-1])
    if not fn.lower().endswith(".pdf"):
        fn += ".pdf"
    tmp = STAGING / owner / fn
    ok, err = P.download_pdf(url, tmp)
    if not ok:
        r.fail(f"{fn}: {err}")
        return
    try:
        status, name = publish(conn, tmp, owner, stem=Path(fn).stem, source_url=url,
                               source_date=it.get("publish_date") or None, sector=sector, broker=broker, r=r)
        (r.new if status in ("new", "scan", "indexed") else r.duplicate)()
        log(f"   {status:9} {fn}  ->  {name}")
        _mark_seen(url_key, url, owner if not sector else f"SECTOR:{owner}", kind="url_seen")
    finally:
        tmp.unlink(missing_ok=True)                    # staging is scratch (D-W2): cleaned after the lake copy


def consensus(conn, t, since_days=30, portals=True, dry=False, actor="CLI_MANUAL", log=print):
    """Settrade IAA: rating / TP history into the DB, plus every linked paper; then the public broker portals."""
    with Receipt("fetch_broker consensus" + (" dry-run" if dry else ""), target=t, actor=actor) as r:
        summary, items, cons, parsed_by = P.fetch_ticker_consensus(t)
        if parsed_by == "node" and not dry:
            today = date.today().isoformat()
            brdb.record_iaa(conn, t, cons, today)
            if summary:
                brdb.record_iaa_summary(conn, t, summary, today)
        elif parsed_by == "regex":
            r.fail("IAA page read by the regex fallback (Node.js missing?): rating / TP not recorded")
        elif parsed_by == "none":
            r.fail("Settrade consensus page not read")
        if since_days > 0:
            items = [it for it in items if P._is_within_since_days(it.get("publish_date", ""), since_days)]
        if portals:
            seen = {it["filename"] for it in items}
            for ext in P.fetch_extra_broker_papers(t, since_days=since_days):
                if ext["filename"] not in seen:
                    seen.add(ext["filename"])
                    items.append(ext)
        for it in items:
            try:
                _fetch_and_publish(conn, r, it, t, dry=dry, log=log)
            except Exception as ex:
                r.fail(f"{it.get('filename')}: {type(ex).__name__}: {ex}")


def sector(conn, all_files=False, dry=False, actor="CLI_MANUAL", log=print):
    """Settrade business-analysis papers -> <lake>/etc/sectors/<SubSector>/ (owner 2026-11-16; under etc/ since 2026-11-21)."""
    with Receipt("fetch_broker sector" + (" dry-run" if dry else ""), target="sectors", actor=actor) as r:
        for it in P.fetch_sector_catalog(update_only=not all_files):
            try:
                _fetch_and_publish(conn, r, it, it["folder"], sector=True, broker=it["research_house"] or None,
                                   dry=dry, log=log)
            except Exception as ex:
                r.fail(f"{it.get('filename')}: {type(ex).__name__}: {ex}")


RE_TISCO_HEAD = re.compile(r"^\s*[A-Z0-9&.\-]+\s*\([^)]*\)\s*-\s*")       # "NEO (BUY, TP Bt27.5) - " (no TP in names)


def tisco_items(conn=None, scope=None, tickers=None):
    """Every Tisco paper in tisco.db, newest first, with: lake = the stock has a lake folder, in_scope = the stock is
    in the chosen list (holdlist / watchlist / alllist / stock), on_disk = the PDF is where the record says."""
    import tisco_db as TD
    want = TD.scope_tickers(scope, tickers)
    c = TD.connect()
    try:
        TD.import_lists(c)
        _tisco_sync_filed(c, conn)
        rows = [dict(r) for r in c.execute("SELECT * FROM papers ORDER BY date DESC, file_name DESC")]
    finally:
        c.close()
    for it in rows:
        it["lake"] = ticker_dir(it["ticker"]).is_dir()
        it["in_scope"] = it["ticker"] in want
        it["on_disk"] = ((TD.INBOX if it["location"] == "inbox" else TD.ARCHIVE) / it["saved_as"]).is_file()
        it["filed"] = bool(it["filed"])
    return rows


def _tisco_sync_filed(c, conn=None):
    """Papers filed before tisco.db existed (by URL in broker_research.db or the registry) -> filed=1."""
    own = conn is None
    conn = conn or brdb.connect()
    try:
        urls = {u for (u,) in conn.execute("SELECT source_url FROM research_papers WHERE source_url LIKE '%tiscosec%'")}
    finally:
        if own:
            conn.close()
    for r in c.execute("SELECT file_name, url, ticker FROM papers WHERE filed=0").fetchall():
        if r["url"] in urls or registry.find(source_key=_tisco_key(r["url"], r["ticker"])):
            c.execute("UPDATE papers SET filed=1 WHERE file_name=?", (r["file_name"],))
    c.commit()


def tisco(conn, scope=None, tickers=None, dry=False, actor="CLI_MANUAL", log=print):
    """Tisco e-Research papers (downloaded by tisco_db's receiver, recorded in data/tisco.db) -> lake.
    1) papers of stocks in the chosen list (default: tisco_prefs.json, holdlist) are filed into references/ -
       from the inbox or, when the list grew later, from the archive on G:;
    2) every PDF still in the local inbox is moved to the archive (sha256-checked) to save local disk.
    Returns the stocks papers were filed for."""
    import tisco_db as TD
    if tickers:
        scope = "stock"
    scope = scope or TD.prefs()["scope"]
    items = tisco_items(conn, scope, tickers)
    todo = [i for i in items if i["in_scope"] and i["on_disk"] and not i["filed"]]
    by_t = {}
    for it in todo:
        by_t.setdefault(it["ticker"], []).append(it)
    log(f"tisco [{scope}]: {len(todo)} paper(s) to file for {len(by_t)} stock(s)")
    c = TD.connect()
    try:
        for t, its in sorted(by_t.items()):
            with Receipt("fetch_broker tisco" + (" dry-run" if dry else ""), target=t, actor=actor) as r:
                for it in its:
                    r.fetched()
                    src = (TD.INBOX if it["location"] == "inbox" else TD.ARCHIVE) / it["saved_as"]
                    slug = re.sub(r"[^A-Za-z0-9]+", "_", RE_TISCO_HEAD.sub("", it["title"])).strip("_") or "paper"
                    try:
                        status, name = publish(conn, src, t, stem=f"{it['date'].replace('-', '')}_TISCO_{slug}",
                                               source_url=it["url"], source_date=it["date"], broker="TISCO", dry=dry, r=r)
                    except Exception as ex:
                        r.fail(f"{it['saved_as']}: {type(ex).__name__}: {ex}")
                        continue
                    (r.new if status in ("new", "scan", "indexed", "dry") else r.duplicate)()
                    log(f"   {status:9} {it['saved_as']}  ->  {name}")
                    if not dry:                      # handled (also a duplicate of a paper from elsewhere): done
                        _mark_seen(_tisco_key(it["url"], t), src, t, kind="url_seen")
                        c.execute("UPDATE papers SET filed=1, lake_file=?, updated_at=? WHERE file_name=?",
                                  (name, TD.now(), it["file_name"]))
                        c.commit()
        local = [r for r in c.execute("SELECT * FROM papers WHERE location='inbox'").fetchall()]
        if dry:
            log(f"tisco: would move {len(local)} inbox PDF(s) to {TD.ARCHIVE}")
        elif local:
            with Receipt("fetch_broker tisco archive", target="TISCO", actor=actor) as r:
                for row in local:
                    r.fetched()
                    try:
                        if TD.move_to_archive(c, row):
                            r.new()
                            r.verify_file(TD.ARCHIVE / row["saved_as"])
                    except Exception as ex:
                        r.fail(f"{row['saved_as']}: {ex}")
                log(f"tisco: moved {r.n['new']} inbox PDF(s) to {TD.ARCHIVE}")
    finally:
        c.close()
    return sorted(by_t)


def _tisco_key(url, t):
    return f"url:{registry.norm_url(url)}|{t}"


def _publish_counted(conn, r, path, owner, **kw):
    """publish() + receipt counters. True when the paper is safely in the lake (new, indexed or already there)."""
    status, name = publish(conn, path, owner, r=r, **kw)
    (r.new if status in ("new", "scan", "indexed") else r.duplicate)()
    return status, name


def _paper_links(html):
    """Does this email link to any paper at all (for any stock)?"""
    return bool(re.search(r"อ่านฉบับเต็ม|cms\.yuanta\.co\.th/emt/[^\"']+\.pdf", html, re.I))


def email_gmail(conn, known, dry=False, no_delete=False, limit=50, since_days=30, actor="CLI_MANUAL", log=print):
    """Bualuang + Yuanta research emails in Gmail -> lake. Trash only emails whose every known-stock paper is safe."""
    import imaplib
    import email as _email
    with Receipt("fetch_broker email gmail" + (" dry-run" if dry else ""), target="gmail", actor=actor) as r:
        user, pw = E.gmail_credentials()
        if not user or not pw:
            r.fail("GMAIL_USER / GMAIL_APP_PASSWORD missing in mydata_bot/.env - Gmail skipped")
            return
        since = (date.today() - timedelta(days=since_days)).strftime("%d-%b-%Y")
        try:
            M = imaplib.IMAP4_SSL("imap.gmail.com")
            M.login(user, pw)
        except Exception as ex:                                      # never echo the address or the password
            r.fail(f"Gmail login refused ({type(ex).__name__})")
            return
        writable = not dry and not no_delete
        M.select("INBOX", readonly=not writable)
        trashed, kept = 0, 0
        try:
            for broker, sender_id in (("BLS", "research@service.bualuang.co.th"), ("YUANTA", "noreply@yuanta.co.th")):
                _, data = M.search(None, f'(SINCE "{since}" TEXT "{sender_id}")')
                ids = E.sort_ids_by_report_date(M, data[0].split() if data and data[0] else [], limit=limit)
                for mid in ids:
                    _, md = M.fetch(mid, "(BODY.PEEK[])")
                    if not md or not md[0]:
                        continue
                    msg = _email.message_from_bytes(md[0][1])
                    sender, subj = E.decode_mime_str(msg.get("From")), E.decode_mime_str(msg.get("Subject"))
                    edate, html = E.parse_email_date(msg, subj), E.get_html_body(msg)
                    if sender_id not in sender.lower() and sender_id not in html.lower():
                        continue
                    if broker == "BLS":
                        if "research" not in subj.lower():
                            continue
                        items = E.extract_bls_items(subj, html, known)
                    else:
                        if "gold corner" in subj.lower():
                            items = []
                        elif "บทวิเคราะห์ประจำวัน" not in subj and "บทวิเคราะห์ประจำวัน" not in html:
                            continue
                        else:
                            items = E.extract_yuanta_items(html, known)
                    if not items and _paper_links(html) and "gold corner" not in subj.lower():
                        kept += 1                                    # papers for stocks we do not follow: leave it
                        continue
                    safe = True
                    for tk, url in items:
                        url_key = f"url:{registry.norm_url(url)}|{tk}"
                        r.fetched()
                        if registry.find(source_key=url_key):
                            r.duplicate()
                            continue
                        if dry:
                            log(f"   would fetch [{broker}] {tk} {edate}  {url[:70]}")
                            continue
                        path, err = E.download_email_pdf(url, STAGING / tk, f"{broker}_{tk}_{edate.replace('-', '')}_")
                        if not path:
                            r.fail(f"{broker} {tk} {edate}: {err}")
                            safe = False
                            continue
                        try:
                            status, name = _publish_counted(conn, r, path, tk, source_url=url, source_date=edate)
                            _mark_seen(url_key, url, tk, kind="url_seen")
                            log(f"   {status:9} [{broker}] {path.name}  ->  {name}")
                        except Exception as ex:
                            r.fail(f"{path.name}: {type(ex).__name__}: {ex}")
                            safe = False
                        finally:
                            path.unlink(missing_ok=True)
                    if safe and writable:
                        E.trash_message(M, mid)
                        trashed += 1
            if trashed:
                M.expunge()
        finally:
            try:
                M.logout()
            except Exception:
                pass
        log(f"   Gmail: {trashed} email(s) moved to Trash, {kept} left (papers only for stocks outside the list)")


def email_outlook(conn, known, dry=False, no_delete=False, limit=0, actor="CLI_MANUAL", log=print):
    """Kasikorn research emails in Outlook -> lake (ks_outlook.ps1 list -> save -> delete only the safe ones)."""
    with Receipt("fetch_broker email outlook" + (" dry-run" if dry else ""), target="outlook", actor=actor) as r:
        try:
            rows = E.run_ks("list", Limit=limit or 0)
        except Exception as ex:
            r.fail(f"Outlook list: {ex}")
            return
        chosen = [(row, E.ks_ticker(row.get("subject", ""), known)) for row in rows if row.get("pdfs")]
        chosen = [(row, tk) for row, tk in chosen if tk]
        if dry:
            for row, tk in chosen:
                r.fetched(len(row["pdfs"]))
                log(f"   would save [KS] {tk} {row['received']}  {row['subject'][:70]}")
            return
        if not chosen:
            return
        work = STAGING / "ks"
        work.mkdir(parents=True, exist_ok=True)
        ids_file = work / "ids.txt"
        ids_file.write_text("\n".join(row["entry_id"] for row, _ in chosen), encoding="utf-8")
        saved = {s["entry_id"]: s for s in E.run_ks("save", Ids=ids_file, OutDir=work)}
        safe_ids = []
        for row, tk in chosen:
            s = saved.get(row["entry_id"])
            if not s or not s.get("ok") or not s.get("files"):
                r.fail(f"KS {tk} {row['received']}: attachments not saved ({(s or {}).get('error', 'no PDF')})")
                continue
            sector = tk == "__HEALTHCARE_SECTOR__"
            owner = E.KS_SECTOR_FOLDER if sector else tk
            safe = True
            for f in map(Path, s["files"]):
                r.fetched()
                try:
                    status, name = _publish_counted(conn, r, f, owner, stem=f"KS_{owner.upper()}_{row['received'].replace('-', '')}_{f.stem}",
                                                    source_date=row["received"], sector=sector, broker="KS" if sector else None)
                    log(f"   {status:9} [KS] {f.name}  ->  {name}")
                except Exception as ex:
                    r.fail(f"{f.name}: {type(ex).__name__}: {ex}")
                    safe = False
                finally:
                    f.unlink(missing_ok=True)
            if safe:
                safe_ids.append(row["entry_id"])
        if safe_ids and not no_delete:
            ids_file.write_text("\n".join(safe_ids), encoding="utf-8")
            res = E.run_ks("delete", Ids=ids_file)
            for x in res:
                if not x.get("ok"):
                    r.fail(f"Outlook delete: {x.get('error')}")
            log(f"   Outlook: {sum(1 for x in res if x.get('ok'))} email(s) moved to Deleted Items")
        ids_file.unlink(missing_ok=True)


def _mark_seen(key, f, t, kind="thstock_seen"):
    """Remember a Thstock file was handled (any outcome) so the next run does not hash it again."""
    c = sqlite3.connect(registry.DB)
    c.execute("INSERT OR IGNORE INTO items VALUES(?,?,?,?,?,?)",
              (key, "", str(f), kind, t, datetime.now().isoformat(timespec="seconds")))
    c.commit()
    c.close()


def pack(conn, tickers, actor="CLI_MANUAL", log=print):
    """Rebuild cards made by an older card version, from the page text stored in the DB."""
    with Receipt("fetch_broker pack", target=",".join(tickers) if len(tickers) <= 5 else f"{len(tickers)} tickers",
                 actor=actor) as r:
        rows = conn.execute(
            "SELECT p.*, pt.ticker FROM research_papers p JOIN paper_tickers pt ON pt.paper_id=p.paper_id "
            "WHERE p.status='ok' AND p.scope='ticker' AND p.extract_version < ? AND pt.ticker IN (%s)"
            % ",".join("?" * len(tickers)), (C.CARD_VERSION, *tickers)).fetchall()
        for p in rows:
            r.fetched()
            pages = [x[0] for x in conn.execute("SELECT text FROM paper_pages WHERE paper_id=? ORDER BY page_no",
                                                (p["paper_id"],))]
            pdf = LAKE / p["rel_path"]
            base = pdf.name[: -len(".pdf")]
            card = C.card_text(pages)
            write_card(pdf.parent, base, {"date": p["publish_date"] or "undated", "date_from": p["date_source"],
                                          "broker": p["broker"] or "?", "kind": p["report_type"], "ticker": p["ticker"],
                                          "title": p["title"] or base, "card": card})
            with conn:
                conn.execute("UPDATE research_papers SET card_text=?, extract_version=?, updated_at=? WHERE paper_id=?",
                             (card, C.CARD_VERSION, datetime.now().isoformat(timespec="seconds"), p["paper_id"]))
            r.new()
            r.verify_file(pdf.parent / (base + ".card.md"))


def export(conn, tickers, actor="CLI_MANUAL", log=print):
    today = date.today().isoformat()
    with Receipt("fetch_broker export", target=",".join(tickers) if len(tickers) <= 5 else f"{len(tickers)} tickers",
                 actor=actor) as r:
        for t in tickers:
            refs = ticker_dir(t) / "references"
            if not refs.is_dir():
                continue
            r.fetched()
            out = refs / "broker_research.md"
            if X.write_ticker_md(conn, t, out, today):
                r.new()
            r.verify_file(out)
        digest = DATA_DIR / "broker_digest.md"
        X.write_digest(conn, list(dict.fromkeys(queue() + list(tickers))), digest, today)   # always the whole queue
        r.verify_file(digest)


def import_db(conn, old_path, log=print):
    """Copy the IAA consensus history of fetch_paper's broker_research.db (only into empty tables)."""
    old = sqlite3.connect(f"file:{Path(old_path).as_posix()}?mode=ro", uri=True)
    for table in ("iaa_consensus_history", "iaa_summary_history"):
        if conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]:
            log(f"{table}: already has rows - not imported")
            continue
        cols = [c[1] for c in old.execute(f"PRAGMA table_info({table})")]
        rows = old.execute(f"SELECT {','.join(cols)} FROM {table}").fetchall()
        with conn:
            conn.executemany(f"INSERT INTO {table}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)
        log(f"{table}: {len(rows)} rows imported")
    old.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--step", nargs="+", choices=STEPS, default=[])
    ap.add_argument("--ticker", nargs="*", default=[], help="default: the queue (holdlist + watchlist, minus blacklist)")
    ap.add_argument("--dry-run", action="store_true", help="backfill: show what would be copied; write nothing")
    ap.add_argument("--limit", type=int, default=None, help="backfill: at most N files per ticker (testing)")
    ap.add_argument("--since-days", type=int, default=30, help="consensus: papers published in the last N days (0 = all)")
    ap.add_argument("--no-portals", action="store_true", help="consensus: Settrade IAA only, skip FSSIA/ASPS/PI/Yuanta/CMS")
    ap.add_argument("--all-sector-files", action="store_true", help="sector: baseline papers too, not only the updates")
    ap.add_argument("--no-delete", action="store_true", help="email: save papers but never trash / delete an email")
    ap.add_argument("--email-limit", type=int, default=50, help="email: at most N emails per source (newest first)")
    ap.add_argument("--no-gmail", action="store_true", help="email: skip Gmail (Bualuang, Yuanta)")
    ap.add_argument("--no-outlook", action="store_true", help="email: skip Outlook (Kasikorn)")
    ap.add_argument("--import-db", default=None, help="old fetch_paper broker_research.db: import IAA history once")
    ap.add_argument("--tisco-scope", choices=("holdlist", "watchlist", "alllist", "stock"), default=None,
                    help="tisco: file papers of this list (default: data/tisco_prefs.json, holdlist); --ticker = stock")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args(argv)
    if not a.step and not a.import_db:
        ap.error("give --step and/or --import-db")
    tickers = [t.upper() for t in a.ticker] or queue()
    conn = brdb.connect()
    try:
        if a.import_db:
            import_db(conn, a.import_db)
        if "backfill" in a.step:
            for t in tickers:
                backfill(conn, t, dry=a.dry_run, limit=a.limit, actor=a.actor)
        if "email" in a.step:
            known = E.known_tickers()
            if not a.no_gmail:
                email_gmail(conn, known, dry=a.dry_run, no_delete=a.no_delete, limit=a.email_limit,
                            since_days=a.since_days or 30, actor=a.actor)
            if not a.no_outlook:
                email_outlook(conn, known, dry=a.dry_run, no_delete=a.no_delete, limit=a.email_limit, actor=a.actor)
        if "consensus" in a.step:
            for t in tickers:
                consensus(conn, t, since_days=a.since_days, portals=not a.no_portals, dry=a.dry_run, actor=a.actor)
        if "sector" in a.step:
            sector(conn, all_files=a.all_sector_files, dry=a.dry_run, actor=a.actor)
        if "tisco" in a.step:
            filed = tisco(conn, scope=a.tisco_scope, tickers=a.ticker, dry=a.dry_run, actor=a.actor)
            if not a.ticker:
                tickers = sorted(set(tickers) | set(filed))     # pack / export the stocks Tisco papers went to
        if a.dry_run:
            return 0
        if "pack" in a.step:
            pack(conn, tickers, a.actor)
        if "export" in a.step:
            export(conn, tickers, a.actor)
    finally:
        conn.close()
    if not a.dry_run:
        # papers, cards and broker_research.md land in references\ -> refresh the index where it is out of date
        import rebuild_index
        rebuild_index.refresh(sorted(set(tickers) | TOUCHED), log=lambda m: print(m, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
