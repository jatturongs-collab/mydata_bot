"""Manual page: last item of the menu, opens on the Fetch summary, every listed manual renders."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")


def test_manual_page_opens_on_fetch_summary():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.switch_page("app_pages/manual.py").run()
    assert not at.exception
    assert at.selectbox(key="manual_pick").value == "Fetch.md"
    assert any("card" in m.value and "pack" in m.value for m in at.markdown)
    import build_docs
    assert all((build_docs.DOC / f).is_file() for f, _t, _d in build_docs.DOCS)


def test_build_docs_converts_tables_and_links():
    import build_docs
    html = build_docs.md_to_html(build_docs.link_md_to_html(
        "# T\n\n| a | b |\n| :--- | :--- |\n| `x` | [m](fetch_set_MANUAL.md) |\n\n- one\n  - two\n"))
    assert "<table>" in html and "<code>x</code>" in html and 'href="fetch_set_MANUAL.html"' in html
    assert "<ul><li>one<ul><li>two</li></ul></li></ul>" in html
