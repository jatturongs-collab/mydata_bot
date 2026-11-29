import pytest
import broker_db as brdb
import broker_export as X


def _seed(conn):
    brdb.record_iaa(conn, "BH", [{"brokerName": "KS", "analystName": "A", "recommend": "BUY", "targetPrice": "245.00",
                                  "lastUpdateDate": "2026-10-01", "lastResearchURL": None}], "2026-10-20")
    brdb.upsert_paper(conn, dict(file_hash="h1", text_sig="s1", file_name="BH_20261001.pdf",
        rel_path="Thstock/BH/paper/BH_20261001.pdf", folder_label="BH/paper", scope="ticker", tickers=["BH"],
        broker="KS", publish_date="2026-10-01", date_source="name", report_type="company", title="3Q26 preview",
        lang="en", source_url=None, status="ok", text_from="pdf", n_pages=1, n_chars=900,
        card_text="Rating: BUY\nTarget price THB245.00\nราคาเป้าหมาย 245 บาท\nInternational patients rose 18% YoY in 3Q26."),
        ["p1"])


def test_no_view_leaks(conn, tmp_path):
    _seed(conn); out = tmp_path / "broker_research.md"
    assert X.write_ticker_md(conn, "BH", out, "2026-10-23")
    md = out.read_text(encoding="utf-8")
    assert md.startswith(X.BANNER.splitlines()[0])
    assert "International patients rose 18% YoY" in md
    for bad in ("BUY", "245", "Target price", "ราคาเป้าหมาย"):
        assert bad not in md, bad
    assert "| KS | A | 2026-10-01 | no |" in md


def test_unchanged_content_not_rewritten(conn, tmp_path):
    _seed(conn); out = tmp_path / "b.md"
    assert X.write_ticker_md(conn, "BH", out, "2026-10-23")
    assert not X.write_ticker_md(conn, "BH", out, "2026-10-24")      # only the Updated: line differs


def test_ticker_without_data_prints_none(conn, tmp_path):
    out = tmp_path / "e.md"; X.write_ticker_md(conn, "ZZZ", out, "2026-10-23")
    assert out.read_text(encoding="utf-8").count("_none_") == 3


def test_strip_views_keeps_thai_sales_lines():
    assert X.strip_views("ยอดขายเพิ่มขึ้น 12%\nคำแนะนำ ซื้อ") == "ยอดขายเพิ่มขึ้น 12%"


@pytest.mark.parametrize("raw,exp", [
    ("BUMRUNGRADHOSPITAL(BHTB)-Seekingoperationalrecovery;DowngradetoHOLDTPTHB160.00_TH (1)", "BUMRUNGRADHOSPITAL(BHTB)-Seekingoperationalrecovery"),
    ("PRARAM9HOSPITAL(PR9 TB) Maintain BUY TP THB22.0", "PRARAM9HOSPITAL(PR9 TB)"),
    ("PRARAM 9 HOSPITAL (PR9 TB) - 2Q24 results at first glance; Maintain BUY TP THB24.0", "PRARAM 9 HOSPITAL (PR9 TB) - 2Q24 results at first glance"),
    ("Company Report BH", "Company Report BH"),
    ("Holding company restructuring", "Holding company restructuring"),
])
def test_clean_title(raw, exp):
    assert X.clean_title(raw) == exp


def test_no_view_in_titles_or_card_names(conn, tmp_path):
    brdb.upsert_paper(conn, dict(file_hash="h9", text_sig="s9",
        file_name="20250730BUMRUNGRADHOSPITAL(BHTB)-DowngradetoHOLDTPTHB160.00_TH.pdf",
        rel_path="Thstock/BH/paper/x.pdf", folder_label="BH/paper", scope="ticker", tickers=["BH"], broker="FSSIA",
        publish_date="2026-10-20", date_source="name", report_type="company",
        title="BUMRUNGRADHOSPITAL(BHTB)-DowngradetoHOLDTPTHB160.00_TH", lang="en", source_url=None, status="ok",
        text_from="pdf", n_pages=1, n_chars=900, card_text="Revenue up 4% YoY."), ["p1"])
    out = tmp_path / "b.md"; X.write_ticker_md(conn, "BH", out, "2026-10-23")
    md = out.read_text(encoding="utf-8").split("\n", 2)[2]          # skip the 2-line banner
    for bad in ("HOLD", "TPTHB", "160.00", ".card.md"):
        assert bad not in md, bad
