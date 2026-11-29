"""Add material page: Myself is the first type, Guru shows a name picker, the caption says where an item goes.
The Add button is never pressed (it would write to the lake)."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")


def _page():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.switch_page("app_pages/add.py").run()
    assert not at.exception
    return at


def test_myself_first_and_not_packed():
    at = _page()
    assert at.selectbox(key="add_type").value == "MYSELF"
    assert any(r"references\myself" in c.value and "NotebookLM: no" in c.value for c in at.caption)


def test_guru_picker_and_ir_packed():
    at = _page()
    at.selectbox(key="add_type").set_value("GURU").run()
    assert at.selectbox(key="add_guru") is not None
    at.selectbox(key="add_type").set_value("IR").run()
    assert any("`transcripts`" in c.value and "NotebookLM: yes" in c.value for c in at.caption)


def test_webcast_with_management_is_packed():
    at = _page()
    at.selectbox(key="add_type").set_value("VIDEO").run()
    at.checkbox(key="add_mgmt").check().run()
    assert any("`transcripts`" in c.value and "NotebookLM: yes" in c.value for c in at.caption)
