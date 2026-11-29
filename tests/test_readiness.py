"""readiness.py, nlm_update.py decisions and new_stock.py guards (temp lake, no network)."""
import json
import sys
from datetime import date

import pytest

import common
import readiness as R


@pytest.fixture
def rlake(lake, monkeypatch):
    import nlm_sync
    import rebuild_index
    monkeypatch.setattr(R, "LAKE", lake)
    monkeypatch.setattr(rebuild_index, "LAKE", lake)
    monkeypatch.setattr(nlm_sync, "INDEX", lake / "notebooks-index.md")
    return lake


def put(lake, rel, text="x"):
    p = lake / "TH" / "ABC" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


@pytest.mark.parametrize("today, expected", [
    (date(2026, 11, 16), (2569, 3)), (date(2026, 11, 13), (2569, 2)), (date(2026, 5, 15), (2569, 1)),
    (date(2026, 3, 1), (2568, 4)), (date(2026, 2, 28), (2568, 3)),
])
def test_expected_quarter(today, expected):
    assert R.expected_quarter(today) == expected


def test_period_index_fy_is_q4():
    assert R.period_index("FY-2568") == R.period_index("Q4-2568") == 2568 * 4 + 4
    assert R.period_index("2568") is None


def test_filings_light(rlake):
    put(rlake, "filings/2026-09-30_FS_Q3-2569_statements.txt")
    put(rlake, "filings/2026-11-13_MDA_Q3-2569.txt")
    rows = {r["check"]: r for r in R.check("ABC", today=date(2026, 11, 16))}
    assert rows["filings"]["light"] == R.GREEN
    rows = {r["check"]: r for r in R.check("ABC", today=date(2027, 3, 2))}      # Q4-2569 now due -> one behind
    assert rows["filings"]["light"] == R.YELLOW and "2569Q4" in rows["filings"]["fix"]


def test_index_red_until_rebuilt(rlake):
    import rebuild_index
    put(rlake, "filings/2026-09-30_FS_Q3-2569_statements.txt")
    put(rlake, "references/2026-11-16_BROKER_X_X_ABC_1.txt")
    row = next(r for r in R.check("ABC") if r["check"] == "index")
    assert row["light"] == R.RED and row["fix"] == "rebuild_index"
    rebuild_index.build(["ABC"], quiet=True)
    row = next(r for r in R.check("ABC") if r["check"] == "index")
    assert row["light"] == R.GREEN, row


def test_unstaged_ignores_redated_copy(rlake):
    put(rlake, "filings/2021-12-31_One-Report_2564.txt")
    put(rlake, "filings/2022-03-30_One-Report_2564.txt", "same report, real publish date")
    put(rlake, "filings/2026-09-30_FS_Q3-2569_statements.txt")
    man = {"sources": [{"name": "ABC_One-Report_2564.txt", "sha256": "0", "files": ["filings/2021-12-31_One-Report_2564.txt"]}]}
    put(rlake, "_nlm_staged/manifest.json", json.dumps(man))
    _man, new, _n = R.unstaged_files(rlake / "TH" / "ABC", "ABC")
    assert new == ["filings/2026-09-30_FS_Q3-2569_statements.txt"]


def test_nlm_update_first_pack_then_delta(rlake, monkeypatch):
    import nlm_update
    calls = []
    monkeypatch.setattr(nlm_update, "_run", lambda script, *a: (calls.append((script, *a)), (0, ""))[1])
    put(rlake, "filings/2026-09-30_FS_Q3-2569_statements.txt")
    assert nlm_update.update("ABC", apply=False) == 0
    assert calls == [("nlm_packer.py", "ABC")]                     # dry run: no upload step
    calls.clear()
    nlm_update.update("ABC", apply=True)
    assert calls[0] == ("nlm_packer.py", "ABC", "--apply") and calls[1][0] == "nlm_sync.py"
    assert "--allow-nonempty" not in calls[1]                      # no notebook in notebooks-index yet
    calls.clear()
    man = {"sources": [{"name": "ABC_FS_2569.txt", "sha256": "0", "files": ["filings/2026-09-30_FS_Q3-2569_statements.txt"]}]}
    put(rlake, "_nlm_staged/manifest.json", json.dumps(man))
    put(rlake, "filings/2026-11-13_MDA_Q3-2569.txt")
    (rlake / "notebooks-index.md").write_text("| ticker | notebook id | files | date |\n|---|---|---|---|\n"
                                               "| ABC | nb-1 | 1 | 2026-11-15 |\n", encoding="utf-8")
    nlm_update.update("ABC", apply=True)
    assert calls[0] == ("nlm_packer.py", "ABC", "--delta", "--apply")
    assert calls[1] == ("nlm_sync.py", "ABC", "--apply", "--allow-nonempty")


def test_new_stock_refuses_blacklist(monkeypatch, capsys):
    import new_stock
    monkeypatch.setattr(common, "read_list", lambda name: ["BAD"] if name == "blacklist" else [])
    monkeypatch.setattr(sys, "argv", ["new_stock.py", "bad"])
    assert new_stock.main() == 2
    assert "blacklist" in capsys.readouterr().out


def test_new_stock_add_to_list(tmp_path, monkeypatch):
    import new_stock
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "watchlist.txt").write_text("AAA\n", encoding="utf-8")
    monkeypatch.setattr(common, "ROOT", tmp_path)
    assert "added" in new_stock.add_to_list("BBB", "watchlist")
    assert "already" in new_stock.add_to_list("BBB", "watchlist")
    assert (tmp_path / "config" / "watchlist.txt").read_text(encoding="utf-8") == "AAA\nBBB\n"
    assert (tmp_path / "config" / "watchlist.bak").is_file()


def test_refresh_rebuilds_only_stale(rlake):
    import rebuild_index
    put(rlake, "references/2026-11-16_BROKER_X_X_ABC_1.txt")
    assert rebuild_index.refresh(["abc", "NOPE"], log=lambda m: None) == ["ABC"]
    assert rebuild_index.refresh(["ABC"], log=lambda m: None) == []          # now up to date: nothing to do
