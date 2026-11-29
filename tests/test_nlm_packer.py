"""nlm_packer: English FS / MD&A twins must not replace the Thai text (RJH MDA_Q3-2569_v2 was English)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import nlm_packer as P  # noqa: E402

THAI = "รายได้จากการดำเนินงานเพิ่มขึ้นจากผู้ป่วยต่างชาติ " * 40
ENG = "Revenue from operations increased from international patients " * 40


def _cands(tmp_path, files):
    f = tmp_path / "filings"
    f.mkdir()
    for name, text in files.items():
        (f / name).write_text(text, encoding="utf-8")
    cands, skipped = P.collect(tmp_path)
    return P.pick(cands, skipped), skipped


def _kept(out):
    return sorted(c["path"].name for c in out)


def test_english_v2_does_not_supersede_thai_v1(tmp_path):
    out, skipped = _cands(tmp_path, {"2026-11-13_MDA_Q3-2569.txt": THAI, "2026-11-13_MDA_Q3-2569_v2.txt": ENG})
    assert _kept(out) == ["2026-11-13_MDA_Q3-2569.txt"]
    assert any("_v2" in f and "English twin" in why for f, why in skipped)


def test_en_subtype_dropped_when_thai_exists(tmp_path):
    out, _ = _cands(tmp_path, {"2026-11-13_MDA_Q3-2569.txt": THAI, "2026-11-13_MDA_Q3-2569_en.txt": ENG})
    assert _kept(out) == ["2026-11-13_MDA_Q3-2569.txt"]


def test_english_only_period_is_kept(tmp_path):
    out, _ = _cands(tmp_path, {"2026-11-13_MDA_Q3-2569_en.txt": ENG, "2026-08-13_MDA_Q2-2569.txt": THAI})
    assert _kept(out) == ["2026-08-13_MDA_Q2-2569.txt", "2026-11-13_MDA_Q3-2569_en.txt"]


def test_real_thai_revision_still_wins(tmp_path):
    out, _ = _cands(tmp_path, {"2026-11-13_MDA_Q3-2569.txt": THAI, "2026-11-20_MDA_Q3-2569_v2.txt": THAI + " แก้ไข"})
    assert _kept(out) == ["2026-11-20_MDA_Q3-2569_v2.txt"]


def test_fs_english_twin_by_text(tmp_path):
    out, _ = _cands(tmp_path, {"2024-12-31_FS_FY-2567_notes.txt": THAI, "2024-12-31_FS_FY-2567_notes_v2.txt": ENG})
    assert _kept(out) == ["2024-12-31_FS_FY-2567_notes.txt"]


def _layer(tmp_path, layer, files):
    d = tmp_path / layer
    d.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")


def test_periodless_company_voice_parses_to_be_year():
    info = P.parse(Path("2015-01-27_IR_ThaiCorporateDay2015.txt"))
    assert info["type"] == "IR" and info["period"] == "2558" and info["year"] == 2558
    assert P.parse(Path("2026-04-20_AGM.md"))["period"] == "2569"
    assert P.parse(Path("2026-11-13_FS_notes.txt")) is None          # FS still needs a period


def test_company_voice_packed_cv_and_opinion_not(tmp_path):
    _layer(tmp_path, "transcripts", {
        "2015-01-27_IR_ThaiCorporateDay2015.txt": THAI,
        "2026-04-20_AGM.md": THAI,
        "2026-10-01_VIDEO_CEO-interview.md": THAI,
        "2026-03-26_JUMP-plus_2569_plan.txt": THAI,
        "2026-03-26_JUMP-plus_2569_plan.card.md": "card",
    })
    _layer(tmp_path, "transcripts/cv", {"2026-10-10_CV_Q4-2569_part01.txt": THAI})
    _layer(tmp_path, "references", {"2026-10-01_VIDEO_Some-channel.md": THAI})
    cands, skipped = P.collect(tmp_path)
    kept = P.pick(cands, skipped)
    got = {c["path"].name: P.CATEGORY[c["type"]] for c in kept}
    assert got == {"2015-01-27_IR_ThaiCorporateDay2015.txt": "IR", "2026-04-20_AGM.md": "AGM",
                   "2026-10-01_VIDEO_CEO-interview.md": "Webcast", "2026-03-26_JUMP-plus_2569_plan.txt": "JUMP-plus"}
    final, _s, _w = P.build(tmp_path, "XYZ")
    assert {s["name"] for s in final} == {"XYZ_IR_2558.txt", "XYZ_AGM_2569.txt", "XYZ_Webcast_2569.txt",
                                          "XYZ_JUMP-plus_2569.txt"}


class _NoReceipt:
    """Stands in for receipt.Receipt so tests do not write the real audit log."""
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __getattr__(self, name):
        return lambda *a, **k: True


def _ir_lake(tmp_path):
    _layer(tmp_path, "transcripts", {
        "2015-01-27_IR_ThaiCorporateDay2015.txt": THAI,
        "2018-05-02_IR_AnalystMeeting.txt": THAI,
        "2026-03-10_IR_Roadshow.txt": THAI,
        "2026-03-13_Oppday_Q4-2568.md": THAI,
    })


def test_ir_first_pack_is_one_source(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "MERGE_TARGET", 10)                       # other categories would split by year
    _ir_lake(tmp_path)
    final, _s, _w = P.build(tmp_path, "XYZ")
    ir = [s for s in final if s["cat"] == "IR"]
    assert [s["name"] for s in ir] == ["XYZ_IR_2558-2569.txt"]
    assert len(ir[0]["items"]) == 3


def test_ir_delta_first_then_one_source_per_update(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "Receipt", _NoReceipt)
    _ir_lake(tmp_path)
    staged = tmp_path / "_nlm_staged"
    staged.mkdir()
    (staged / "manifest.json").write_text(json.dumps({"sources": [
        {"name": "XYZ_Oppday_2568.txt", "category": "Oppday", "files": ["transcripts/2026-03-13_Oppday_Q4-2568.md"]}]}), encoding="utf-8")

    P.delta(tmp_path, "XYZ", None, apply=True)                       # first IR pack: everything in one source
    man = json.loads((staged / "manifest.json").read_text(encoding="utf-8"))
    ir = [s for s in man["sources"] if s["category"] == "IR"]
    assert [s["name"] for s in ir] == ["XYZ_IR_2558-2569.txt"] and len(ir[0]["files"]) == 3
    assert ir[0]["added"]                                            # when it was packed

    _layer(tmp_path, "transcripts", {"2026-11-20_IR_IPD-update.txt": THAI})
    P.delta(tmp_path, "XYZ", None, apply=True)                       # next update: one new source, new files only
    man = json.loads((staged / "manifest.json").read_text(encoding="utf-8"))
    ir = [s for s in man["sources"] if s["category"] == "IR"]
    assert [s["name"] for s in ir] == ["XYZ_IR_2558-2569.txt", "XYZ_IR_update_2026-11-20.txt"]
    assert ir[1]["files"] == ["transcripts/2026-11-20_IR_IPD-update.txt"]

    _layer(tmp_path, "transcripts", {"2026-11-20_IR_second-call.txt": THAI})
    P.delta(tmp_path, "XYZ", None, apply=True)                       # same day again: a new name, never overwritten
    man = json.loads((staged / "manifest.json").read_text(encoding="utf-8"))
    assert [s["name"] for s in man["sources"] if s["category"] == "IR"][-1] == "XYZ_IR_update_2026-11-20_v2.txt"


def test_agm_ir_papers_never_supersede_each_other(tmp_path):
    """Website AGM / IR papers share a slug by accident (UTP: notice 2022-02 vs minutes 2022-05, invitation vs _v2
    supporting doc): different documents, so all are kept. fetch_ir_web already drops byte-identical copies."""
    t = tmp_path / "transcripts"
    t.mkdir()
    names = ["2022-02-01_AGM_1-2565.txt", "2022-05-01_AGM_1-2565.txt",
             "2024-04-01_AGM_1.2567.txt", "2024-04-01_AGM_1.2567_v2.txt",
             "2018-11-01_IR_deck.txt", "2020-08-01_IR_deck.txt"]
    for n in names:
        (t / n).write_text(THAI, encoding="utf-8")
    cands, skipped = P.collect(tmp_path)
    out = P.pick(cands, skipped)
    assert _kept(out) == sorted(names)
    assert not any("superseded" in why for _, why in skipped)


def test_fs_versions_still_supersede(tmp_path):
    out, skipped = _cands(tmp_path, {"2026-11-13_FS_Q3-2569_statements.txt": THAI,
                                     "2026-11-14_FS_Q3-2569_statements_v2.txt": THAI})
    assert _kept(out) == ["2026-11-14_FS_Q3-2569_statements_v2.txt"]
