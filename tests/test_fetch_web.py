"""fetch_web: link picking, dates, markdown, index dedupe, lake guard; and the Tools -> Fetch_Web tab (no network)."""
import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_web as fw  # noqa: E402

INDEX = """<html><body><nav><a href="./about.html">About</a><a href="./insights.html">Insights</a></nav>
<a href="./reports/2026/11/edvantage-group-00382-hk-equity-research/index.html">Read report</a>
<a href="./reports/2026/11/edvantage-group-00382-hk-equity-research/index.html">Edvantage Group (00382.HK) Equity Research</a>
<a href="./reports/2026/10/tianli-01773/">Tianli</a><a href="./styles/x/y/a.css">css</a>
<a href="https://other.com/a/b/c/d">elsewhere</a><a href="mailto:x@y.z">mail</a></body></html>"""


def test_find_links_same_site_deep_unique_longest_text():
    got = fw.find_links(INDEX, "https://abcdfundth.com/insights")
    assert [g["url"] for g in got] == ["https://abcdfundth.com/reports/2026/11/edvantage-group-00382-hk-equity-research/",
                                       "https://abcdfundth.com/reports/2026/10/tianli-01773/"]
    assert got[0]["text"].startswith("Edvantage")
    assert [g["url"] for g in fw.find_links(INDEX, "https://abcdfundth.com/insights", match="tianli")] == \
        ["https://abcdfundth.com/reports/2026/10/tianli-01773/"]


def test_norm_url_treats_index_html_and_slash_alike():
    assert fw.norm_url("https://A.com/r/x/index.html#top") == fw.norm_url("https://a.com/r/x/")


def test_article_date_meta_then_url():
    soup = BeautifulSoup('<meta property="article:published_time" content="2026-11-02">', "html.parser")
    assert fw.article_date(soup, "https://a.com/r/2026/10/x/") == ("2026-11-02", "page")
    assert fw.article_date(BeautifulSoup("<p>hi</p>", "html.parser"), "https://a.com/r/2026/10/x/") == ("2026-10-01", "url")


def test_markdown_keeps_headings_lists_tables_and_frames():
    page = '<main><h1>Title</h1><iframe src="doc.htm"></iframe></main>'
    frame = ('<html><body><h2>Key</h2><p>Cash <b>RMB737m</b></p><ul><li>one</li></ul>'
             '<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2|3</td></tr></table>'
             '<img src="data:image/png;base64,AAAA" alt="logo"></body></html>')
    keep, flat = fw.inline_frames(page, "https://a.com/r/", {fw.norm_url("https://a.com/r/doc.htm"): ("https://a.com/r/doc.htm", frame)})
    assert "srcdoc" in keep and ' src="doc.htm"' not in keep
    md = fw.html_to_md(flat, "https://a.com/r/", "Title")
    for s in ("# Title", "## Key", "Cash **RMB737m**", "- one", "| A | B |", "| 1 | 2\\|3 |", "[image: logo]"):
        assert s in md
    assert "base64" not in md


def test_index_dedupe_needs_files_on_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(fw, "WEB_DIR", tmp_path / "data")
    monkeypatch.setattr(fw, "GLOBAL_INDEX", tmp_path / "data" / "index.jsonl")
    row = {"fetched_at": "t", "date": "2026-11-02", "title": "x", "url": "https://a.com/r/2026/11/x/",
           "html": "a.html", "pdf": "a.pdf", "md": "a.md", "sha256": "s", "status": "SAVED"}
    fw.append_index(tmp_path, row)
    fw.append_index(tmp_path, {**row, "url": "https://a.com/r/2026/11/y/"})
    rows = fw.read_index(tmp_path)
    assert len(rows) == 2 and (tmp_path / "data" / "index.jsonl").is_file()
    assert fw._done_urls(tmp_path, rows) == {}                     # files missing -> fetch again
    for n in ("a.html", "a.pdf", "a.md"):
        (tmp_path / n).write_text("x")
    assert set(fw._done_urls(tmp_path, rows)) == {fw.norm_url(row["url"]), fw.norm_url("https://a.com/r/2026/11/y/")}


def test_destination_must_be_inside_lake(tmp_path, monkeypatch):
    monkeypatch.setattr(fw, "LAKE", tmp_path / "lake")
    assert fw.check_dest(tmp_path / "lake" / "HK" / "China_school")
    with pytest.raises(ValueError):
        fw.check_dest(tmp_path / "elsewhere")


def test_tools_tab_fetch_web():
    app = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")
    at = AppTest.from_file(app, default_timeout=30).run()
    at.switch_page("app_pages/fetch.py").run()
    assert not at.exception
    assert at.button(key="fw_start").disabled
    at.text_input(key="fw_url").set_value("https://abcdfundth.com/insights").run()
    at.text_input(key="fw_dest").set_value(r"C:\not_the_lake").run()
    assert at.button(key="fw_start").disabled and any("inside the data lake" in e.value for e in at.error)
    at.text_input(key="fw_dest").set_value(str(fw.LAKE / "HK" / "China_school")).run()   # conftest: temp lake
    assert not at.button(key="fw_start").disabled
    assert any("fetch_web.py --url https://abcdfundth.com/insights --dest" in c.value for c in at.code)
