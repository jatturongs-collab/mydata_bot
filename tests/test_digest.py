import datetime
import broker_db as brdb
import broker_export as X

E = lambda b, rec="BUY", tp="45": {"brokerName": b, "recommend": rec, "targetPrice": tp, "lastUpdateDate": "x"}


def _md(conn, tmp_path, as_of="2026-10-23"):
    out = tmp_path / "d.md"; X.write_digest(conn, ["BH"], out, as_of, days=7); return out.read_text(encoding="utf-8")


def test_backfill_is_not_news(conn, tmp_path):
    brdb.record_iaa(conn, "BH", [E("KS"), E("ASPS")], "2026-10-20")
    assert "No changes." in _md(conn, tmp_path)


def test_rating_tp_new_and_dropped(conn, tmp_path):
    brdb.record_iaa(conn, "BH", [E("KS", tp="45"), E("ASPS", rec="HOLD"), E("CGS")], "2026-10-01")
    brdb.record_iaa(conn, "BH", [E("KS", tp="49.5"), E("ASPS", rec="BUY"), E("DAOL")], "2026-10-21")
    md = _md(conn, tmp_path)
    assert "TP 45.00→49.50 (+10.0%)" in md and "rating HOLD→BUY" in md
    assert "| BH | DAOL | new coverage |" in md and "| BH | CGS | dropped from IAA |" in md
    assert md.startswith("<!-- OWNER ONLY")


def test_old_changes_outside_window_ignored(conn, tmp_path):
    brdb.record_iaa(conn, "BH", [E("KS", tp="45")], "2026-09-01")
    brdb.record_iaa(conn, "BH", [E("KS", tp="50")], "2026-09-10")
    assert "No changes." in _md(conn, tmp_path)


def _paper(conn, h, pub):
    brdb.upsert_paper(conn, dict(file_hash=h, text_sig=h, file_name=h + ".pdf", rel_path="Thstock/BH/paper/" + h + ".pdf",
        folder_label="BH/paper", scope="ticker", tickers=["BH"], broker="KS", publish_date=pub, date_source="name",
        report_type="company", title="T " + h, lang="en", source_url=None, status="ok", text_from="pdf",
        n_pages=1, n_chars=500, card_text="x"), ["p"])


def test_backfilled_old_papers_are_not_news(conn, tmp_path):
    _paper(conn, "old", "2025-07-30"); _paper(conn, "nodate", None); _paper(conn, "fresh", datetime.date.today().isoformat())
    md = _md(conn, tmp_path, as_of=datetime.date.today().isoformat())
    assert "T fresh" in md and "T old" not in md and "T nodate" not in md
