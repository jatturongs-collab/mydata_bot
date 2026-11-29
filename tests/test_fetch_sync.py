"""fetch_sync: required FS / MD&A / One Report flagged red when missing (filing deadlines), optional items never red,
default ticks, and the step plan. Uses a temporary lake; nothing is fetched."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common  # noqa: E402
import fetch_sync as S  # noqa: E402

TODAY = date(2026, 11, 21)          # expected quarter Q3-2569, One Report FY 2568


@pytest.fixture
def lake(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "LAKE", tmp_path)
    monkeypatch.setattr(S, "optional_rows", lambda T: [])        # ThaiVI / broker / news / NotebookLM read real DBs
    base = tmp_path / "TH" / "XYZ"
    (base / "filings").mkdir(parents=True)
    (base / "transcripts").mkdir()
    return base


def _touch(base, *names):
    for n in names:
        (base / n).write_text("x", encoding="utf-8")


def _rows(T="XYZ"):
    return {r["key"]: r for r in S.status(T, today=TODAY)}


def test_required_report_year():
    assert S.required_report_year(date(2026, 3, 31)) == 2567
    assert S.required_report_year(date(2026, 4, 1)) == 2568


def test_all_required_present_is_green(lake):
    _touch(lake, "filings/2026-11-13_FS_Q3-2569_statements.pdf", "filings/2026-11-13_MDA_Q3-2569.pdf",
           "filings/2026-03-26_One-Report_2568.pdf")
    rows = _rows()
    assert all(rows[k]["light"] == S.GREEN for k in ("fs", "mda", "report"))
    assert S.errors(rows.values()) == []


def test_missing_required_is_red_error(lake):
    _touch(lake, "filings/2026-11-13_FS_Q3-2569_statements.pdf", "filings/2025-03-20_One-Report_2567.pdf")
    rows = _rows()
    assert rows["fs"]["light"] == S.GREEN
    assert rows["mda"]["light"] == S.RED and rows["mda"]["required"]
    assert rows["report"]["light"] == S.RED and "2568" in rows["report"]["text"]
    assert {r["key"] for r in S.errors(rows.values())} == {"mda", "report"}


def test_no_oppday_is_optional_grey(lake):
    rows = _rows()
    assert rows["oppday"]["light"] == S.GREY and not rows["oppday"]["required"]


def test_default_choice():
    rows = [{"key": "fs", "light": S.GREEN, "required": True}, {"key": "mda", "light": S.RED, "required": True},
            {"key": "oppday", "light": S.YELLOW, "required": False}, {"key": "news", "light": S.YELLOW, "required": False},
            {"key": "thaivi", "light": S.GREY, "required": False}, {"key": "nlm", "light": S.YELLOW, "required": False}]
    assert S.default_choice(rows) == {"mda", "oppday", "nlm"}


def test_steps_plan():
    plan = S.steps("XYZ", {"fs", "report", "thaivi"}, "upload", "T", today=TODAY)
    names = [n for n, _s, _a in plan]
    assert names == ["fetch_update", "fetch_thaivi", "rebuild_index", "notebooklm", "readiness"]
    fu = plan[0][2]
    assert fu[:7] == ["XYZ", "--period", "2569Q3", "--case", "7", "--parts", "fs,report"]
    assert plan[3][1] == "nlm_update.py" and "--apply" in plan[3][2]
    off = S.steps("XYZ", {"mda"}, "off", "T", today=TODAY)
    assert off[0][2][6] == "fs" and [s for n, s, _a in off if n == "notebooklm"] == [None]
    prev = S.steps("XYZ", set(), "preview", "T", today=TODAY)
    assert [n for n, _s, _a in prev][0] == "rebuild_index" and "--apply" not in prev[1][2]
