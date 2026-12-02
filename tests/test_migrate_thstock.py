"""migrate_thstock: IR deck names, one FS file per document, text twins for FS periods already in the lake."""
import naming
import migrate_thstock as mt


def test_ir_type_routes_to_transcripts():
    assert naming.make_name("2015-03-05", "IR", slug="Analyst_Meeting", ext=".pdf") == "2015-03-05_IR_Analyst_Meeting.pdf"
    assert naming.folder_for("IR") == "transcripts"


def test_ir_slug_drops_epoch_final_and_version():
    assert mt.ir_slug("Q1_2015_Opportunity_Day_v2_4June15_1433412903.49225") == "Q1_2015_Opportunity_Day_4June15"
    assert mt.ir_slug("TASCO-Opp-Day-No.2-2024-FINAL-website-v1") == "TASCO-Opp-Day-No.2-2024"
    assert mt.ir_slug("ThaiCorporateDay2015") == "ThaiCorporateDay2015"


def _fs_folder(tmp_path, old_format=True):
    d = tmp_path / "FS3_Year2566_Annual"
    d.mkdir()
    for stem, exts in (("FINANCIAL_STATEMENTS", (".XLS", ".xlsx")), ("NOTES", (".DOC", ".docx")), ("AUDITOR_REPORT", (".DOC", ".docx"))):
        for e in exts if old_format else exts[1:]:
            (d / f"{stem}{e}").write_bytes(b"x")
        (d / f"{stem}.md").write_text("text", encoding="utf-8")
    return d


def test_fs_items_one_file_per_document_prefers_new_office_format(tmp_path):
    d = _fs_folder(tmp_path)
    names = sorted(i.name for i in mt.fs_items(d, "2023-12-31", "FY-2566", False, "t"))
    assert names == ["2023-12-31_FS_FY-2566_auditor-report.docx", "2023-12-31_FS_FY-2566_auditor-report.txt",
                     "2023-12-31_FS_FY-2566_notes.docx", "2023-12-31_FS_FY-2566_notes.txt",
                     "2023-12-31_FS_FY-2566_statements.txt", "2023-12-31_FS_FY-2566_statements.xlsx"]


def test_fs_items_period_in_lake_adds_only_twins_under_lake_names(tmp_path):
    d = _fs_folder(tmp_path, old_format=False)
    lake = {"statements": "2023-12-31_FS_FY-2566_statements", "notes": "2023-12-31_FS_FY-2566_notes"}
    items = mt.fs_items(d, "2024-02-15", "FY-2566", False, "t", lake)
    assert sorted(i.name for i in items) == ["2023-12-31_FS_FY-2566_notes.txt", "2023-12-31_FS_FY-2566_statements.txt"]
    assert all(i.src.suffix == ".md" for i in items)


def test_main_runs_several_tickers_and_writes_one_summary_row_each(tmp_path, monkeypatch):
    import csv, sys
    th = tmp_path / "Thstock"
    fsd = th / "AAA" / "set" / "factsheet"
    fsd.mkdir(parents=True)
    (fsd / "factsheet_set_AAA.md").write_text("set factsheet", encoding="utf-8")
    monkeypatch.setattr(mt, "TH", th)
    monkeypatch.setattr(sys, "argv", ["migrate_thstock.py", "aaa, zzz", "--pdf", "copy"])     # dry run; ZZZ missing
    mt.main()
    summary = sorted((mt.LOG_DIR / "migrate_runs").glob("summary_*.csv"))[-1]
    with summary.open(encoding="utf-8", newline="") as h:
        rows = list(csv.DictReader(h))
    assert [r["ticker"] for r in rows] == ["AAA", "ZZZ"]
    assert rows[0]["mode"] == "dry-run" and rows[0]["new"] == "1" and rows[0]["status"] == "planned"
    assert rows[1]["status"] == "ERROR"
    assert (mt.LOG_DIR / "plan_AAA.csv").is_file()
    assert not (mt.LAKE / "TH" / "AAA").exists()           # dry run copies nothing


def test_oppday_names_use_event_date_and_subtypes(tmp_path, monkeypatch):
    """Slides take the SET event date (oppday/events.json), not the PDF date; English deck = slides-en;
    the YouTube transcript gets subtype 'transcript' (RJH Q3-2569 had slides 2026-11-15 vs transcript 2026-11-16)."""
    import json
    monkeypatch.setattr(mt, "TH", tmp_path / "TH")
    monkeypatch.setattr(mt, "LAKE", tmp_path / "lake")
    opp = tmp_path / "TH" / "RJH" / "set" / "oppday"
    opp.mkdir(parents=True)
    for n in ("oppday_2026_Q3_11988.pdf", "oppday_2026_Q3_11988_en.pdf"):
        (opp / n).write_bytes(b"%PDF-1.4 x")
    (opp / "events.json").write_text(json.dumps({"11988": {"date": "2026-11-16"}}), encoding="utf-8")
    ot = tmp_path / "TH" / "RJH" / "set" / "oppday_t"
    ot.mkdir()
    (ot / "oppday_2026_Q3_2026-11-16_bR637Sew5_M.th_clean.md").write_text("x", encoding="utf-8")
    items, needs, _ = mt.plan("RJH")
    names = {i.name for i in items}
    assert "2026-11-16_Oppday_Q3-2569_slides.pdf" in names
    assert "2026-11-16_Oppday_Q3-2569_slides-en.pdf" in names
    assert "2026-11-16_Oppday_Q3-2569_transcript.md" in names


def test_broker_names_no_doubled_code_and_by_code():
    import fetch_broker as F
    assert F.split_stem("KS_RJH_316009") == (None, "KS", "RJH_316009")
    assert F.split_stem("20260511-RJH-by-ASPS-EN") == ("2026-05-11", "ASPS", "RJH-by-ASPS-EN")
    assert F.split_stem("Growth_driven_by_tourism")[1] is None


def test_jump_plus_named_like_oppday(tmp_path):
    jp = tmp_path / "jump-plus"
    jp.mkdir()
    cases = {"jump_RJH0_JUMP%2B_Plan_Year_2026-2028_TH": ("เผยแพร่เมื่อวันที่ 31/03/2569", "2026-03-31_JUMP-plus_2569_plan.pdf"),
             "jump_RJH2_Progress_Update_Q2_Year_2569_TH": ("รายงานฉบับนี้เผยแพร่เมื่อวันที่ 28/08/2569",
                                                          "2026-08-28_JUMP-plus_Q2-2569_progress.pdf")}
    for stem, (line, want) in cases.items():
        (jp / f"{stem}.pdf").write_bytes(b"%PDF x")
        (jp / f"{stem}.md").write_text(f"# t\n{line}\n", encoding="utf-8")
        it = mt.jump_item(jp / f"{stem}.pdf")
        assert it.name == want and it.folder == "transcripts"
    (jp / "jump_X_Plan_Year_2026-2028_TH.pdf").write_bytes(b"%PDF x")
    assert isinstance(mt.jump_item(jp / "jump_X_Plan_Year_2026-2028_TH.pdf"), str)     # no date -> needs decision
    assert mt.JUMP_DOC.search("RJH0_JUMP+_Plan_Year_2026-2028_TH")                     # never a broker paper


def test_registry_row_counts_only_while_its_lake_file_exists(tmp_path, monkeypatch):
    """TRT 2026-12-02: lake folder deleted, registry kept its rows -> filings / AGM papers skipped as duplicates."""
    monkeypatch.setattr(mt.registry, "DB", tmp_path / "registry.db")
    kept = tmp_path / "kept.txt"
    kept.write_text("x", encoding="utf-8")
    mt.registry.register("file:aaa|TRT", kept, "filing", "TRT", sha="aaa")
    mt.registry.register("file:bbb|TRT", tmp_path / "gone.txt", "filing", "TRT", sha="bbb")
    assert mt._registered_here("aaa", "TRT") is True
    assert mt._registered_here("bbb", "TRT") is False      # file gone: copy it again
    assert mt._registered_here("ccc", "TRT") is False
    assert mt.registry.find_live(sha="bbb") is None and mt.registry.find(sha="bbb")   # old find() still sees the row
