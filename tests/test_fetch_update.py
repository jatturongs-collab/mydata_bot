"""fetch_update: case -> fetch_set flags, status rules, lake diff, summary CSV."""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch_update as U  # noqa: E402

FS_SKIPS = {"--skip-fs", "--skip-fs2", "--skip-fs3", "--skip-mda"}


def _flags(case, parts=None):
    return set(U.fetch_set_args("VIH", "2569Q3", U.parts_for(case, parts), "auto", "T"))


@pytest.mark.parametrize("case,fs,opp,rep", [(1, 1, 0, 0), (2, 1, 1, 0), (3, 1, 1, 1), (4, 0, 1, 0), (5, 0, 1, 1),
                                             (6, 0, 0, 1)])
def test_cases_map_to_fetch_set_flags(case, fs, opp, rep):
    f = _flags(case)
    assert (not (FS_SKIPS & f)) == bool(fs) and (FS_SKIPS <= f) != bool(fs)
    assert ("--with-transcripts" in f) == bool(opp) and ("--skip-oppday" in f) != bool(opp)
    assert ("--with-reports" in f) == bool(rep)
    assert {"--skip-set-factsheet", "--skip-jitta", "--period", "2569Q3", "--nlm", "auto"} <= f


def test_case7_free_choice_and_refusals():
    assert U.parts_for(7, ["report", "fs"]) == ("fs", "report")
    with pytest.raises(ValueError):
        U.parts_for(7, [""])
    with pytest.raises(ValueError):
        U.parts_for(7, ["fs", "news"])
    with pytest.raises(ValueError):
        U.parts_for(8)


def test_classify_and_error_lines():
    lines = ["  ✅ บันทึก FS_202611", "  ❌ FS_202611_x: HTTP 403", "⚠️ ดึง JUMP+ ล้มเหลว: boom",
             "   ⏳ Oppday สไลด์: ยังไม่มี", "  ⚠️ NotebookLM update did not finish (rc=1)"]
    errs = U.error_lines(lines)
    assert len(errs) == 3 and errs[0].startswith("❌")
    assert U.classify(0, False, ["x"], errs) == "PARTIAL"
    assert U.classify(0, False, [], []) == "NO_NEW"
    assert U.classify(0, False, ["x"], []) == "SUCCESS"
    assert U.classify(1, False, ["x"], []) == "FAILED"
    assert U.classify(0, True, [], []) == "FAILED"


def test_lake_diff_by_type(tmp_path, monkeypatch):
    monkeypatch.setattr(U.common, "LAKE", tmp_path)
    base = tmp_path / "TH" / "VIH"
    (base / "filings").mkdir(parents=True)
    (base / "transcripts" / "cv").mkdir(parents=True)
    (base / "filings" / "2026-08-13_FS_Q2-2569_notes.txt").write_text("x")
    before = U.lake_files("VIH")
    for n in ("filings/2026-11-13_FS_Q3-2569_notes.txt", "filings/2026-11-13_MDA_Q3-2569.pdf",
              "transcripts/2026-12-01_Oppday_Q3-2569_slides.pdf", "transcripts/cv/2026-12-02_CV_Q4-2569_qa.txt"):
        (base / n).write_text("x")
    new = sorted(U.lake_files("VIH") - before)
    assert len(new) == 4
    assert U.by_type(new) == {"FS": 1, "MDA": 1, "Oppday": 1, "other": 1}


def test_summary_csv_columns(tmp_path):
    p = U.write_summary([{"ticker": "VIH", "status": "NO_NEW", "errors": "a | b", "extra": "ignored"}],
                        tmp_path / "s.csv")
    rows = list(csv.DictReader(p.open(encoding="utf-8")))
    assert list(rows[0]) == U.SUMMARY_FIELDS and rows[0]["errors"] == "a | b"
