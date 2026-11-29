"""fetch_ir_web: date parsing, table parsing, TH/EN merge, naming; Tools -> Fetch_IR_web tab loads (no run started)."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

import fetch_ir_web as irw

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")
ROW = ('<tr><td> {d} </td><td> {title} </td><td> {cat} </td><td><a href="{pdf}">dl</a>'
       '<a href="https://www.youtube.com/live/x">play</a></td></tr>')
PDF = "https://ex.com/wp-content/uploads/2026/11/Analyst-Meeting-No.-04-2026-Q3-26.pdf"


def test_parse_date_buddhist_and_others():
    assert irw.parse_date("16/11/2569") == "2026-11-16"
    assert irw.parse_date("16/11/2026") == "2026-11-16"
    assert irw.parse_date("5 Mar 2015") == "2015-03-05"
    assert irw.parse_date("16 พ.ย. 2569") == "2026-11-16"
    assert irw.parse_date("Analyst meeting (Q1/2017)") is None


def test_th_and_en_rows_merge_into_one_file():
    th = "<table>" + ROW.format(d="16/11/2569", title="ประชุมนักวิเคราะห์ ไตรมาส 3", cat="analyst-meeting-th", pdf=PDF) + "</table>"
    en = "<table>" + ROW.format(d="16/11/2026", title="Analyst Meeting (Q3/2026)", cat="analyst-meeting", pdf=PDF) + "</table>"
    items = irw.merge(irw.parse_page(th, "https://ex.com/") + irw.parse_page(en, "https://ex.com/?lang=en"))
    assert len(items) == 1
    it = items[0]
    assert it["date"] == "2026-11-16" and it["title_th"] and it["title_en"] == ["Analyst Meeting (Q3/2026)"]
    assert it["links"] == ["https://www.youtube.com/live/x"]
    assert irw.slug_of(it) == "Analyst-Meeting-No.-04-2026-Q3-26"
    assert irw.type_of(it) == "IR"


def test_no_date_falls_back_to_upload_folder_and_agm_routes_to_filings():
    html = '<p>Notice</p><a href="/wp-content/uploads/2023/03/AW-Notice_2022_EN_1678000000.12.pdf">AGM notice</a>'
    it = irw.merge(irw.parse_page(html, "https://ex.com/"))[0]
    assert it["date"] == "2023-03-01" and it["date_src"] == "date from url"
    assert irw.slug_of(it) == "AW-Notice_2022_EN"
    assert irw.type_of(it) == "AGM"


def test_tools_tab_dry_run_defaults():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.switch_page("app_pages/fetch.py").run()
    assert not at.exception
    assert at.segmented_control(key="irw_mode").value == "Dry run"
    assert at.button(key="irw_start").disabled                      # no ticker yet
    at.text_input(key="irw_ticker").set_value("tasco").run()
    assert not at.button(key="irw_start").disabled                  # TASCO example URLs prefilled
    cmd = next(c.value for c in at.code if "fetch_ir_web.py" in c.value)
    assert "fetch_ir_web.py TASCO --url" in cmd and "--threads 4" in cmd
    at.segmented_control(key="irw_mode").set_value("Apply").run()
    assert at.button(key="irw_start").disabled                      # no plan in the test data dir


def test_card_layout_download_links_skip_rules_and_types():
    html = ('<div><p>20 August 2026</p><h4>Earning Results Q2/2026</h4>'
            '<a href="https://hub.optiwise.io/en/documents/1/download">Download</a></div>'
            '<div><p>21 August 2026</p><h4>Management Discussion and Analysis Q2/2026</h4>'
            '<a href="https://hub.optiwise.io/en/documents/2/htc-mdna-2q2026-en.pdf">Download</a></div>'
            '<div><p>1 July 2026</p><h4>Fact Sheet 6M/2026</h4>'
            '<a href="https://hub.optiwise.io/en/documents/3/htc-factsheet-6m2026.pdf">Download</a></div>'
            '<footer><a href="/files/htc-personal-data-protection-th.pdf">Personal Information Protection Policy</a></footer>')
    items = {i["url"].split("/")[-2]: i for i in irw.merge(irw.parse_page(html, "https://www.haadthip.com/en/"))}
    deck = items["1"]
    assert deck["date"] == "2026-08-20" and deck["title_en"] == ["Earning Results Q2/2026"]
    assert irw.slug_of(deck) == "Earning-Results-Q2-2026" and irw.skip_reason(deck) == "" and irw.type_of(deck) == "IR"
    assert irw.skip_reason(items["2"]).startswith("filing")
    assert irw.type_of(items["3"]) == "FACTSHEET"
    policy = next(i for i in items.values() if "protection" in i["url"])
    assert irw.skip_reason(policy) == "site policy page"


def test_save_and_remove_urls_from_the_tab():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.switch_page("app_pages/fetch.py").run()
    at.text_input(key="irw_ticker").set_value("htc").run()
    assert at.button(key="irw_save").disabled and at.button(key="irw_remove").disabled
    at.text_area(key="irw_urls_HTC").set_value("https://www.haadthip.com/en/investor-relations/home\nnot a url").run()
    assert any("not a web address" in w.value for w in at.warning)
    at.button(key="irw_save").click().run()
    assert irw.load_sites()["HTC"] == ["https://www.haadthip.com/en/investor-relations/home"]
    assert at.button(key="irw_save").disabled and not at.button(key="irw_remove").disabled
    at.button(key="irw_remove").click().run()
    assert "HTC" not in irw.load_sites()
