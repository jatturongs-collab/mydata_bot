"""Phase 2: portal parsing (ported), consensus + sector steps (network faked), one PDF for several owners, politeness."""
from datetime import date, timedelta

import requests

import broker_portals as P
import fetch_broker as F
import registry

TXT = "Hospital earnings preview. International patients rose 18% YoY in 3Q26. " * 12
IAA = {"overall": {"overall": [{"totalCoverage": 3, "buy": 2, "hold": 1, "sell": 0, "lastPrice": 10.0,
                                 "medianTargetPrice": 12.0, "averageTargetPrice": 12.5}]},
       "info": {"consensuses": [
           {"brokerName": "KS", "analystName": "A", "recommend": "BUY", "targetPrice": 12.0,
            "lastUpdateDate": date.today().isoformat(), "lastResearchURL": "https:\\u002F\\u002Fx\\u002FKS_BH_1.pdf"},
           {"brokerName": "ASPS", "analystName": "B", "recommend": "HOLD", "targetPrice": 11.0,
            "lastUpdateDate": "2026-10-02", "lastResearchURL": None}]}}


# ------------------------------------------------------------- parsing (ported from fetch_paper tests)
def test_parse_iaa_keeps_raw_consensuses_but_items_need_pdf():
    summary, items, cons = P.parse_iaa("BH", IAA)
    assert [i["broker"] for i in items] == ["KS"] and items[0]["file_url"] == "https://x/KS_BH_1.pdf"
    assert [c["brokerName"] for c in cons] == ["KS", "ASPS"]
    assert summary["total_coverage"] == 3 and summary["available_papers_count"] == 1
    assert P.parse_iaa("BH", None) == (None, [], [])


def test_parse_yuanta_portal_and_since_days(monkeypatch):
    recent = date.today() - timedelta(days=3)
    old = date.today() - timedelta(days=45)
    html = f"""
    <tr><td>{recent:%d/%m/%Y}</td><td><a href=openfile.php?file=7_261022073549_kQTs0.pdf&id=87725&channel=web&striu=abc> BCH - ราคาหุ้นสะท้อนความกังวล - UPDATE </a></td></tr>
    <tr><td>{old:%d/%m/%Y}</td><td><a href=openfile.php?file=7_260814131640_vbf2D.pdf&id=86000&channel=web&striu=abc> BCH - รายงานเก่า - RESULT </a></td></tr>
    <tr><td>{recent:%d/%m/%Y}</td><td><a href=openfile.php?file=3_261022075202_vHCqB.pdf&id=87730&channel=web&striu=abc> TECHNICAL - BCH, CK </a></td></tr>
    """
    parsed = P.parse_yuanta_portal_html(html)
    assert len(parsed) == 2                                          # technical (3_*) filtered out
    monkeypatch.setattr(P, "_YUANTA_PORTAL_CACHE", parsed)
    items = P.fetch_yuanta_papers("BCH", since_days=30)
    assert [i["filename"] for i in items] == [f"YUANTA_BCH_{recent:%Y%m%d}_7_261022073549_kQTs0.pdf"]
    assert "striu=&" not in items[0]["file_url"] and items[0]["file_url"].endswith("striu=")


# ------------------------------------------------------------- politeness
def test_every_request_sends_the_honest_user_agent(monkeypatch):
    seen = []

    def fake(self, method, url, *a, **k):
        seen.append(k.get("headers", {}).get("User-Agent"))
        raise requests.ConnectionError("offline test")
    monkeypatch.setattr(requests.Session, "request", fake)
    monkeypatch.setattr(P, "DELAY", 0)
    P.download_pdf("https://example.invalid/a.pdf", "x.pdf", max_retries=1)
    try:
        P.SESSION.get("https://example.invalid/", headers={"User-Agent": "Mozilla/5.0 Chrome"})
    except requests.ConnectionError:
        pass
    assert seen == [P.UA, P.UA] and "MyData-research-bot" in P.UA


def test_refused_download_is_not_retried(monkeypatch, tmp_path):
    calls = []

    class Resp:
        status_code = 403
    monkeypatch.setattr(P.SESSION, "get", lambda *a, **k: calls.append(1) or Resp())
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    assert P.download_pdf("https://x/a.pdf", tmp_path / "a.pdf") == (False, "HTTP 403") and len(calls) == 1


# ------------------------------------------------------------- consensus step (network faked)
def _fake_web(monkeypatch, make_pdf, tmp_path, parsed_by="node", extra=()):
    s, items, cons = P.parse_iaa("BH", IAA)
    monkeypatch.setattr(P, "fetch_ticker_consensus", lambda t: (s, items, cons, parsed_by))
    monkeypatch.setattr(P, "fetch_extra_broker_papers", lambda t, since_days=30: list(extra))
    texts = {"https://x/KS_BH_1.pdf": TXT, "https://p/PI_BH_2.pdf": TXT + " PI paper"}
    calls = []

    def dl(url, dest, max_retries=3):
        calls.append(url)
        make_pdf(dest, [texts[url]])
        return True, ""
    monkeypatch.setattr(P, "download_pdf", dl)
    return calls


def test_consensus_records_iaa_publishes_papers_and_cleans_staging(lake, conn, make_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")
    extra = [{"filename": f"{date.today():%Y%m%d}_PI_BH_2.pdf", "file_url": "https://p/PI_BH_2.pdf",
              "publish_date": date.today().isoformat(), "broker": "PI"}]
    calls = _fake_web(monkeypatch, make_pdf, tmp_path, extra=extra)
    F.consensus(conn, "BH")
    assert {r[0] for r in conn.execute("select broker from iaa_consensus_history")} == {"KS", "ASPS"}
    assert conn.execute("select total_coverage from iaa_summary_history").fetchone()[0] == 3
    names = sorted(p.name for p in (lake / "TH" / "BH" / "references").glob("*.pdf"))
    assert len(names) == 2 and any("_BROKER_KS_" in n for n in names) and any("_BROKER_PI_" in n for n in names)
    assert not list((tmp_path / "staging").rglob("*.pdf"))                    # staging cleaned
    F.consensus(conn, "BH")                                                   # second run: URLs already handled
    assert len(calls) == 2


def test_regex_fallback_records_nothing_and_warns(lake, conn, make_pdf, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")
    _fake_web(monkeypatch, make_pdf, tmp_path, parsed_by="regex")
    F.consensus(conn, "BH")
    assert conn.execute("select count(*) from iaa_consensus_history").fetchone()[0] == 0
    out = capsys.readouterr().out
    assert "[WARNING] fetch_broker consensus BH" in out and "rating / TP not recorded" in out
    assert list((lake / "TH" / "BH" / "references").glob("*.pdf"))          # the papers are still fetched


def test_failed_download_publishes_nothing(lake, conn, tmp_path, monkeypatch):
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")
    s, items, cons = P.parse_iaa("BH", IAA)
    monkeypatch.setattr(P, "fetch_ticker_consensus", lambda t: (s, items, cons, "node"))
    monkeypatch.setattr(P, "fetch_extra_broker_papers", lambda t, since_days=30: [])
    monkeypatch.setattr(P, "download_pdf", lambda url, dest, max_retries=3: (False, "HTTP 403"))
    F.consensus(conn, "BH")
    assert not (lake / "TH" / "BH" / "references").exists()
    assert not registry.find(source_key="url:x/KS_BH_1.pdf|BH")             # refused URL is tried again next time


# ------------------------------------------------------------- sector step
def test_sector_papers_go_to_lake_sectors(lake, conn, make_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")
    item = {"subsector": "Health Care Services", "folder": P.sector_slug("Health Care Services"),
            "research_house": "K Research", "publish_date": "2026-11-02",
            "file_url": "https://media.settrade.com/x/health-update.pdf", "filename": "health-update.pdf"}
    monkeypatch.setattr(P, "fetch_sector_catalog", lambda update_only=True: [item])
    monkeypatch.setattr(P, "download_pdf", lambda url, dest, max_retries=3: (make_pdf(dest, [TXT]), (True, ""))[1])
    F.sector(conn)
    folder = lake / "etc" / "sectors" / "Health-Care-Services"
    assert [p.name for p in folder.glob("*.pdf")] == ["2026-11-02_BROKER_KRESEARCH_health-update.pdf"]
    assert (folder / "2026-11-02_BROKER_KRESEARCH_health-update.card.md").is_file()
    row = conn.execute("select scope, folder_label from research_papers").fetchone()
    assert tuple(row) == ("sector", "sectors/Health-Care-Services")
    assert conn.execute("select count(*) from paper_tickers").fetchone()[0] == 0


def test_portal_dates_become_iso():
    assert P.iso_date("23/01/2569") == "2026-01-23" and P.iso_date("2026-11-13T11:36:21+07:00") == "2026-11-13"
    assert P.iso_date("5/2/2026") == "2026-02-05" and P.iso_date("") is None and P.iso_date("31/02/2569") is None


def test_sector_thai_date_names_the_file(lake, conn, make_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")
    item = {"folder": "Hospital", "research_house": "SCB EIC", "publish_date": "23/01/2569",
            "file_url": "https://media.settrade.com/x/hospital.pdf", "filename": "hospital.pdf"}
    monkeypatch.setattr(P, "fetch_sector_catalog", lambda update_only=True: [item])
    monkeypatch.setattr(P, "download_pdf", lambda url, dest, max_retries=3: (make_pdf(dest, [TXT]), (True, ""))[1])
    F.sector(conn)
    assert [p.name for p in (lake / "etc" / "sectors" / "Hospital").glob("*.pdf")] == ["2026-01-23_BROKER_SCBEIC_hospital.pdf"]


def test_sector_slug_is_an_english_folder_name():
    assert P.sector_slug("Food & Beverage") == "Food-Beverage" and P.sector_slug(" ") == "Other"


# ------------------------------------------------------------- one PDF, several owners; self-heal
def test_same_pdf_for_two_stocks_keeps_two_db_rows(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20260731_LHS_CPALL,WHA_Trading-Ideas.pdf", [TXT])
    F.publish(conn, src, "CPALL")
    F.publish(conn, src, "WHA")
    rows = conn.execute("select p.rel_path, t.ticker from research_papers p join paper_tickers t "
                        "on t.paper_id=p.paper_id order by t.ticker").fetchall()
    assert [(r[1], r[0].split("/")[1]) for r in rows] == [("CPALL", "CPALL"), ("WHA", "WHA")]


def test_pdf_already_in_lake_but_unknown_is_indexed_not_copied(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20261007_ASPS_BH_q.pdf", [TXT])
    refs = lake / "TH" / "BH" / "references"
    refs.mkdir(parents=True)
    (refs / "2026-10-07_BROKER_ASPS_BH_q.pdf").write_bytes(src.read_bytes())
    status, name = F.publish(conn, src, "BH")
    assert (status, name) == ("indexed", "2026-10-07_BROKER_ASPS_BH_q.pdf")
    assert len(list(refs.glob("*.pdf"))) == 1 and (refs / "2026-10-07_BROKER_ASPS_BH_q.card.md").is_file()
    assert conn.execute("select count(*) from research_papers").fetchone()[0] == 1
