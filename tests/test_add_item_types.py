"""add_item routes (2026-11-20): Myself / CV / ThaiVI deep dive / named guru -> references; IR / AGM -> transcripts."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import add_item as A  # noqa: E402
import common  # noqa: E402


@pytest.fixture
def lake(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "LAKE", tmp_path)
    monkeypatch.setattr(A.registry, "find", lambda *a, **k: None)
    (tmp_path / "TH" / "RJH").mkdir(parents=True)
    return tmp_path / "TH" / "RJH"


def _dry(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["add_item.py", "--ticker", "RJH", "--why", "test", "--text", "hello",
                                      "--date", "2026-11-20", "--dry-run", *args])
    A.main()
    return capsys.readouterr().out


@pytest.mark.parametrize("args, folder, name", [
    (["--type", "MYSELF"], "references/myself", "2026-11-20_MYSELF_item.md"),
    (["--type", "CV", "--source", "visit"], "references/cv", "2026-11-20_CV_visit.md"),
    (["--type", "THAIVI-deepdive", "--source", "pop"], "references/thaivi_deepdive", "2026-11-20_THAIVI-deepdive_pop.md"),
    (["--type", "GURU", "--guru", "Pop"], "references/guru/pop", "2026-11-20_GURU_pop.md"),
    (["--type", "GURU", "--guru", "eaw", "--source", "FB post"], "references/guru/eaw", "2026-11-20_GURU_eaw-FB-post.md"),
    (["--type", "IR", "--source", "IR call"], "transcripts", "2026-11-20_IR_IR-call.md"),
    (["--type", "AGM", "--source", "AGM 2569"], "transcripts", "2026-11-20_AGM_AGM-2569.md"),
])
def test_routes(lake, monkeypatch, capsys, args, folder, name):
    out = _dry(monkeypatch, capsys, *args)
    assert str(lake / folder / name) in out


def test_guru_name_rules(lake, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        _dry(monkeypatch, capsys, "--type", "GURU")
    with pytest.raises(SystemExit):
        _dry(monkeypatch, capsys, "--type", "GURU", "--guru", "two words")


def test_card_tiers():
    ns = lambda **k: type("A", (), {"management": False, **k})()
    assert A.tier_of(ns(type="MYSELF")) == "own-view"
    assert A.tier_of(ns(type="CV")) == "management-claims"
    assert A.tier_of(ns(type="PAPER")) == "opinion"
