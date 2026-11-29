"""Fetch page -> Tools tab (Migration Raw) loads with safe defaults; the start button is never clicked (it would copy real files)."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "streamlit_app.py")


def _tools():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.switch_page("app_pages/fetch.py").run()
    assert not at.exception
    return at


def _cmd(at):
    return next(c.value for c in at.code if "migrate_thstock.py" in c.value)


def test_migration_tab_defaults_to_dry_run_with_copy():
    at = _tools()
    assert at.segmented_control(key="mig_mode").value == "Dry run"
    assert at.segmented_control(key="mig_pdf").value == "Copy"
    assert at.button(key="mig_start").disabled                      # no ticker yet
    at.text_input(key="mig_one").set_value("tasco").run()
    assert not at.button(key="mig_start").disabled
    assert "migrate_thstock.py TASCO --pdf copy --actor MANUAL_DASHBOARD" in _cmd(at)


def test_apply_needs_a_dry_run_plan_and_review():
    at = _tools()
    at.text_input(key="mig_one").set_value("NOPLAN").run()
    at.segmented_control(key="mig_mode").set_value("Apply").run()
    assert at.button(key="mig_start").disabled
    assert any("dry run first" in w.value for w in at.warning)
    at.toggle(key="mig_reviewed").set_value(True).run()
    assert at.button(key="mig_start").disabled                      # still no plan file
    assert "--apply" in _cmd(at)
