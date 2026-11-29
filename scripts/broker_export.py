#!/usr/bin/env python3
"""broker_export.py - per-ticker broker_research.md (no TP, no rating) and the owner digest (with them).
Ported 2026-11-16 from C:/ai/script/fetch_paper/broker_export.py. Called by fetch_broker.py --step export.

    <lake>/TH/<T>/references/broker_research.md   derived index, rewritten like MANIFEST.md (owner 2026-11-16)
    mydata_bot/data/broker_digest.md               OWNER ONLY: rating / TP changes; never inside the lake
"""
import datetime as dt
import re
from pathlib import Path

import broker_db as brdb  # noqa: F401  (callers pass a broker_db connection)

BANNER: str = (
    "<!-- SECOND SOURCE (tier 2). Built by mydata_bot/scripts/fetch_broker.py from broker_research.db. -->\n"
    "> **Tier 2 — context and cross-check only.** Broker target prices, ratings and upside are deliberately left out. Do not use anything here for valuation."
)

RE_STRIP_VIEWS = re.compile(
    r"\b(BUY|HOLD|SELL|REDUCE|ACCUMULATE|OUTPERFORM|UNDERPERFORM|NEUTRAL|SWITCH)\b"
    r"|target price|\bTP\b|fair value|fair price|upside|downside|12M target|previous target|prior target"
    # the card header written by broker_card.card_text()
    r"|^- (rating|target price|previous target|close price|upside)\b"
    r"|ราคาเป้าหมาย|ราคาพื้นฐาน|ราคาเหมาะสม|มูลค่าพื้นฐาน|มูลค่าเหมาะสม|คำแนะนำ|เป้ำหมำย"
    # a Thai rating word standing alone or in quotes ("ซื้อ", ถือ, ขาย), not inside a word such as ซื้อขาย / ยอดขาย
    r"|[“\"](ซื้อเก็งกำไร|ทยอยซื้อ|ทยอยขาย|ขายทำกำไร|ซื้อ|ถือ|ขาย)[”\"]"
    r"|(^|\s)(ซื้อเก็งกำไร|ทยอยซื้อ|ทยอยขาย|ขายทำกำไร|ซื้อ|ถือ|ขาย)(\s|$)",
    re.IGNORECASE,
)
EXTRACT_CHARS = 2500      # per paper in broker_research.md: the summary bullets and the start of the body

RE_CLEAN_TITLE = re.compile(
    r"(maintain|downgrad|upgrad|initiat|reiterat)\w*\s*(to\s*)?(buy|hold|sell|reduce|accumulate|outperform|underperform|neutral|trading\s*buy)"
    r"|(buy|hold|sell|reduce|accumulate|outperform|underperform|neutral)\s*tp"
    r"|\btp\s*(?:thb|bt)?\s*[\d.,]+"
    r"|target\s*price",
    re.IGNORECASE,
)


def clean_title(title: str) -> str:
    if not title:
        return "(title hidden)"
    m = RE_CLEAN_TITLE.search(title)
    s = title[:m.start()] if m else title
    s = s.rstrip(" -;:,(")
    if s:
        return s
    tk = re.search(r"\(([A-Z0-9-]{2,8})[ _]?TB\)|_([A-Z0-9-]{2,8})_T\s*SA", title, re.IGNORECASE)
    if tk:
        return (tk.group(1) or tk.group(2)).upper()
    return "(title hidden)"


def strip_views(text: str) -> str:
    if not text:
        return ""
    kept = [ln for ln in text.splitlines() if not RE_STRIP_VIEWS.search(ln)]
    # a card heading ("## Our view") left with nothing under it goes too
    out = []
    for i, ln in enumerate(kept):
        if ln.startswith("## "):
            rest = next((x for x in kept[i + 1:] if x.strip()), "")
            if not rest or rest.startswith("## "):
                continue
        out.append(ln)
    return "\n".join(out)


def _clip(text: str, n: int) -> str:
    """At most n characters, cut at a line end when one is near."""
    if len(text) <= n:
        return text
    cut = text.rfind("\n", 0, n)
    return text[:cut] if cut > n // 2 else text[:n]


def _normalize_ignoring_updated(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.startswith("Updated:"))


def write_if_changed(path: Path, text: str) -> bool:
    path = Path(path)
    if path.is_file():
        old_text = path.read_text(encoding="utf-8", errors="replace")
        if _normalize_ignoring_updated(old_text) == _normalize_ignoring_updated(text):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def _cutoff_date(as_of: str, days: int) -> str:
    d = dt.date.fromisoformat(as_of[:10])
    return (d - dt.timedelta(days=days)).isoformat()


def write_ticker_md(conn, ticker: str, out_path: Path, as_of: str, window_days: int = 90) -> bool:
    t = ticker.strip().upper()
    cutoff = _cutoff_date(as_of, window_days)

    iaa_rows = conn.execute(
        "SELECT broker, analyst, last_update_date, research_url "
        "FROM v_iaa_current WHERE ticker=? ORDER BY broker",
        (t,),
    ).fetchall()

    papers = conn.execute(
        "SELECT p.* FROM research_papers p "
        "JOIN paper_tickers pt ON pt.paper_id = p.paper_id "
        "WHERE pt.ticker=? AND p.status='ok' "
        "ORDER BY CASE WHEN p.publish_date IS NULL OR p.publish_date='' THEN 1 ELSE 0 END ASC, "
        "p.publish_date DESC, p.file_name DESC LIMIT 30",
        (t,),
    ).fetchall()

    lines = [
        BANNER,
        f"# Broker research: {t}",
        f"Updated: {as_of} | Window: {window_days} days",
        "",
        "## Coverage (Settrade IAA)",
    ]

    if not iaa_rows:
        lines.append("_none_")
    else:
        n_cov = len(iaa_rows)
        k_upd = sum(
            1
            for r in iaa_rows
            if r["last_update_date"] and cutoff <= r["last_update_date"][:10] <= as_of[:10]
        )
        lines.append(f"{n_cov} broker(s) currently list {t}; {k_upd} updated in the last {window_days} days.")
        lines.append("| broker | analyst | last update | paper on Settrade |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for r in iaa_rows:
            brk = r["broker"] or "-"
            an = r["analyst"] or "-"
            upd = r["last_update_date"] or "-"
            has_pdf = "yes" if r["research_url"] else "no"
            lines.append(f"| {brk} | {an} | {upd} | {has_pdf} |")

    lines.extend(["", "## Papers (newest first)"])
    if not papers:
        lines.append("_none_")
    else:
        lines.append("Cards: each paper in this folder has a reading card beside it (same name, ending `card.md`); "
                     "full text in the same-name `.txt`.")
        lines.append("| date | broker | type | title | card | pages |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
        for p in papers:
            dt_str = p["publish_date"] if p["publish_date"] else "?"
            brk = p["broker"] or "?"
            rtype = p["report_type"] or "other"
            title = clean_title(p["title"] or p["file_name"])[:70]
            card_ref = "yes" if p["card_text"] else "-"
            n_pg = p["n_pages"] if p["n_pages"] is not None else "-"
            lines.append(f"| {dt_str} | {brk} | {rtype} | {title} | {card_ref} | {n_pg} |")

    lines.extend(["", "## Recent extracts"])
    recent_by_broker = []
    seen_brokers = set()
    for p in papers:
        pdate = p["publish_date"]
        if not pdate or not (cutoff <= pdate[:10] <= as_of[:10]):
            continue
        b_key = p["broker"] or p["file_name"]
        if b_key in seen_brokers:
            continue
        seen_brokers.add(b_key)
        recent_by_broker.append(p)
        if len(recent_by_broker) >= 3:
            break

    if not recent_by_broker:
        lines.append("_none_")
    else:
        for p in recent_by_broker:
            dt_str = p["publish_date"] or "?"
            brk = p["broker"] or "?"
            title = clean_title(p["title"] or p["file_name"])
            cleaned = _clip(strip_views(p["card_text"] or ""), EXTRACT_CHARS).strip()
            lines.append(f"### {dt_str} · {brk} · {title}")
            lines.append(cleaned if cleaned else "_none_")
            lines.append("")
        if lines[-1] == "":
            lines.pop()

    content = "\n".join(lines) + "\n"
    return write_if_changed(out_path, content)


def _in_window(date_str: str | None, start_exclusive: str, end_inclusive: str) -> bool:
    if not date_str:
        return False
    d = date_str[:10]
    return start_exclusive < d <= end_inclusive


def write_digest(conn, tickers: list[str], out_path: Path, as_of: str, days: int = 7) -> bool:
    as_of_d = as_of[:10]
    start_excl = _cutoff_date(as_of_d, days)
    pub_cutoff_30 = _cutoff_date(as_of_d, 30)
    events: list[tuple[str, str, str, str]] = []  # (ticker, broker, event, date)

    clean_tickers = list(dict.fromkeys(t.strip().upper() for t in tickers if t.strip()))
    for t in clean_tickers:
        row_min = conn.execute(
            "SELECT MIN(first_seen) FROM iaa_consensus_history WHERE ticker=?", (t,)
        ).fetchone()
        first_snapshot = row_min[0] if row_min else None

        iaa_rows = conn.execute(
            "SELECT * FROM iaa_consensus_history WHERE ticker=? ORDER BY id ASC", (t,)
        ).fetchall()

        for r in iaa_rows:
            f_seen = r["first_seen"]
            if f_seen and f_seen != first_snapshot and _in_window(f_seen, start_excl, as_of_d):
                prev = conn.execute(
                    "SELECT * FROM iaa_consensus_history "
                    "WHERE ticker=? AND broker=? AND id < ? ORDER BY id DESC LIMIT 1",
                    (t, r["broker"], r["id"]),
                ).fetchone()

                if prev is None or prev["gone_since"] is not None:
                    ev = "new coverage"
                elif (prev["recommend"] or "") != (r["recommend"] or ""):
                    ev = f"rating {prev['recommend'] or '-'}→{r['recommend'] or '-'}"
                elif prev["target_price"] != r["target_price"] and (
                    prev["target_price"] is not None and r["target_price"] is not None
                ):
                    p_tp = float(prev["target_price"])
                    n_tp = float(r["target_price"])
                    pct = ((n_tp - p_tp) / p_tp * 100.0) if p_tp else 0.0
                    ev = f"TP {p_tp:.2f}→{n_tp:.2f} ({pct:+.1f}%)"
                elif prev["target_price"] != r["target_price"]:
                    p_str = f"{float(prev['target_price']):.2f}" if prev["target_price"] is not None else "-"
                    n_str = f"{float(r['target_price']):.2f}" if r["target_price"] is not None else "-"
                    ev = f"TP {p_str}→{n_str}"
                else:
                    ev = "update"
                events.append((t, r["broker"], ev, f_seen[:10]))

            g_since = r["gone_since"]
            if g_since and _in_window(g_since, start_excl, as_of_d):
                events.append((t, r["broker"], "dropped from IAA", g_since[:10]))

        paper_rows = conn.execute(
            "SELECT p.broker, p.title, p.file_name, p.publish_date, p.created_at "
            "FROM research_papers p JOIN paper_tickers pt ON pt.paper_id = p.paper_id "
            "WHERE pt.ticker=? AND p.status='ok'",
            (t,),
        ).fetchall()
        for pr in paper_rows:
            c_date = (pr["created_at"] or "")[:10]
            pub_date = (pr["publish_date"] or "")[:10]
            if _in_window(c_date, start_excl, as_of_d) and pub_date and pub_date >= pub_cutoff_30:
                title = pr["title"] or pr["file_name"]
                events.append((t, pr["broker"] or "?", f"new paper: {title}", pub_date))

    lines = [
        "<!-- OWNER ONLY: contains broker target prices and ratings. Not a source for analysis reports. -->",
        "# Broker digest",
        f"Updated: {as_of} | last {days} days",
        "",
    ]

    if not events:
        lines.append("No changes.")
    else:
        events.sort(key=lambda x: x[3], reverse=True)
        events.sort(key=lambda x: x[0])
        lines.append("| ticker | broker | event | date |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for tk, brk, ev, d_str in events:
            lines.append(f"| {tk} | {brk} | {ev} | {d_str} |")

    content = "\n".join(lines) + "\n"
    return write_if_changed(out_path, content)
