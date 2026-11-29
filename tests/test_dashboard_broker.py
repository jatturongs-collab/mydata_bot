"""Phase 4: the dashboard pages that show broker papers load without errors (scratch lake / data from conftest).
The Fetch page's run button is never clicked here: it would start real downloads."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")


def _app():
    return AppTest.from_file(APP, default_timeout=30).run()


def test_broker_page_loads_empty_and_switches_views():
    at = _app()
    at.switch_page("app_pages/broker.py").run()
    assert not at.exception
    assert [m.label for m in at.metric][:2] == ["Stock papers", "Sector papers"]
    for view in ("Sectors", "Digest", "Stocks"):
        at.segmented_control(key="broker_view").set_value(view).run()
        assert not at.exception, view


def test_fetch_page_has_the_broker_card_with_safe_defaults():
    at = _app()
    at.switch_page("app_pages/fetch.py").run()
    assert not at.exception
    assert at.get_by_key("broker_steps").value == ["consensus", "pack", "export"]     # email is opt-in
    assert at.toggle(key="broker_no_gmail").value is True
    assert at.toggle(key="broker_dry").value is False
    at.segmented_control(key="broker_scope").set_value("Choose").run()
    assert at.button(key="broker_run").disabled                                       # no ticker picked yet


def test_status_page_has_broker_columns():
    at = _app()
    assert not at.exception
    stocks = next(df.value for df in at.dataframe if "ticker" in df.value.columns)
    assert {"broker papers", "newest broker paper"} <= set(stocks.columns)
