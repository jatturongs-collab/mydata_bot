"""fetch_sync tab: Quick update is gone from the sidebar, the tab renders, picking a stock shows the status table.
Run / Fetch buttons are never pressed (they would fetch for real)."""
import os
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")


def _fetch_page():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.switch_page("app_pages/fetch.py").run()
    assert not at.exception
    return at


def test_no_quick_update_in_sidebar():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not any("Quick update" in s.value for s in at.sidebar.subheader)


def test_one_stock_status_table():
    base = Path(os.environ["MYDATA_LAKE"]) / "TH" / "ZZSYNC" / "filings"    # scratch lake from conftest
    base.mkdir(parents=True, exist_ok=True)
    import readiness
    y, q = readiness.expected_quarter()
    (base / f"2026-11-13_FS_Q{q}-{y}_statements.pdf").write_text("x", encoding="utf-8")
    at = _fetch_page()
    at.selectbox(key="fsy_one").set_value("ZZSYNC").run()
    assert not at.exception
    assert any("MD&A" in e.value and f"Q{q}-{y}" in e.value for e in at.error)       # required MD&A missing -> red
    assert at.segmented_control(key="fsy_nlm_ZZSYNC").value == "upload"
    assert any("Runs: fetch_update" in c.value for c in at.caption)
