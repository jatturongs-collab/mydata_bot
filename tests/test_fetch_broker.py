"""fetch_broker.py: publish into the lake (create-only, twin, card, DB, registry), duplicates, pack, export, backfill."""
import fetch_broker as F
import broker_card as C
import broker_db
import registry

TXT = "Hospital earnings preview. International patients rose 18% YoY in 3Q26. " * 12


def refs(lake, t="BH"):
    return lake / "TH" / t / "references"


def test_publish_writes_pdf_twin_card_db_and_registry(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20261007_ASPS_BH_Bh_691007.pdf", [TXT, "Page two " * 50])
    status, name = F.publish(conn, src, "bh")
    assert (status, name) == ("new", "2026-10-07_BROKER_ASPS_BH_Bh_691007.pdf")
    r = refs(lake)
    assert registry.sha256_of(r / name) == registry.sha256_of(src)
    twin = (r / "2026-10-07_BROKER_ASPS_BH_Bh_691007.txt").read_text(encoding="utf-8")
    assert twin.startswith("<!-- page 1 -->") and "<!-- page 2 -->" in twin
    card = (r / "2026-10-07_BROKER_ASPS_BH_Bh_691007.card.md").read_text(encoding="utf-8")
    assert "SECOND SOURCE" in card and "International patients rose 18% YoY" in card
    p = conn.execute("select * from research_papers").fetchone()
    assert (p["rel_path"], p["broker"], p["publish_date"], p["status"], p["extract_version"]) == \
           ("TH/BH/references/2026-10-07_BROKER_ASPS_BH_Bh_691007.pdf", "ASPS", "2026-10-07", "ok", C.CARD_VERSION)
    assert conn.execute("select ticker from paper_tickers").fetchone()[0] == "BH"
    assert conn.execute("select count(*) from paper_pages").fetchone()[0] == 2
    assert registry.find(source_key=f"file:{registry.sha256_of(src)}|BH")


def test_same_file_twice_and_same_text_other_name_are_duplicates(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "YUANTA_BH_20260730_7_abc.pdf", [TXT])
    assert F.publish(conn, src, "BH")[0] == "new"
    assert F.publish(conn, src, "BH")[0] == "duplicate"
    copy = tmp_path / "in" / "20260730_YUANTA_BH_Company_Update.pdf"
    make_pdf(copy, [TXT])                                     # same text, different bytes and name
    assert F.publish(conn, copy, "BH")[0] == "duplicate"
    assert len(list(refs(lake).glob("*.pdf"))) == 1


def test_same_paper_for_two_tickers_lands_in_both(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20260730_LHS_BH,OSP_Trading-Ideas.pdf", [TXT])
    assert F.publish(conn, src, "BH")[0] == "new" and F.publish(conn, src, "OSP")[0] == "new"
    assert list(refs(lake, "OSP").glob("*.pdf"))


def test_pointer_file_name_is_reused(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "BLS_BH_358138.pdf", [TXT])
    r = refs(lake)
    r.mkdir(parents=True)
    (r / "2025-01-31_BROKER_BLS_from-migration.pdf.link.md").write_text(
        f"---\ntype: pdf-link\nsha256: {registry.sha256_of(src)}\n---\n", encoding="utf-8")
    status, name = F.publish(conn, src, "BH", links=F.link_bases(r))
    assert (status, name) == ("new", "2025-01-31_BROKER_BLS_from-migration.pdf")
    assert (r / "2025-01-31_BROKER_BLS_from-migration.pdf.link.md").is_file()     # pointer left as it was


def test_pointer_name_with_rating_is_not_reused(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20260320_FSSIA_CPALL_x.pdf", [TXT])
    r = refs(lake, "CPALL")
    r.mkdir(parents=True)
    (r / "2026-03-20_BROKER_UNK_CPALL-Inflationarywinner-MaintainBUYTPTHB60.00_.pdf.link.md").write_text(
        f"---\nsha256: {registry.sha256_of(src)}\n---\n", encoding="utf-8")
    status, name = F.publish(conn, src, "CPALL", links=F.link_bases(r))
    assert name == "2026-03-20_BROKER_FSSIA_CPALL_x.pdf"


def test_existing_file_is_never_overwritten(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20261007_ASPS_BH_x.pdf", [TXT])
    r = refs(lake)
    r.mkdir(parents=True)
    (r / "2026-10-07_BROKER_ASPS_BH_x.pdf").write_bytes(b"someone else's file")
    status, name = F.publish(conn, src, "BH")
    assert name == "2026-10-07_BROKER_ASPS_BH_x_v2.pdf"
    assert (r / "2026-10-07_BROKER_ASPS_BH_x.pdf").read_bytes() == b"someone else's file"


def test_broker_code_from_text_when_name_has_none(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "260714_Company Report_BH_T SA_9P.pdf", ["KS Research company report. " + TXT])
    status, name = F.publish(conn, src, "BH")
    assert name.startswith("2026-07-14_BROKER_KS_Company-Report_BH_T")


def test_rating_and_tp_never_reach_the_file_name(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20250805BUMRUNGRADHOSPITAL(BHTB)-Eyespositive3Q25guidance;MaintainHOLDTPTHB193.00_TH.pdf",
                   ["FSS INTERNATIONAL company report. " + TXT])
    status, name = F.publish(conn, src, "BH")
    assert name == "2025-08-05_BROKER_FSSIA_BUMRUNGRADHOSPITAL-BHTB--Eyespositive3Q25guidance.pdf"
    assert "HOLD" not in name and "193" not in name


def test_settrade_publish_date_beats_page_text_and_file_date(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "PST_BH_358708.pdf", [TXT])
    status, name = F.publish(conn, src, "BH", source_date="2026-11-13T11:36:21+07:00")
    assert name.startswith("2026-11-13_BROKER_PST_")
    assert conn.execute("select date_source from research_papers").fetchone()[0] == "source"


def test_image_only_pdf_is_copied_without_card(lake, conn, make_pdf, tmp_path):
    src = make_pdf(tmp_path / "in" / "20261001_KS_BH_scan.pdf", [""])
    status, name = F.publish(conn, src, "BH")
    assert status == "scan" and (refs(lake) / name).is_file()
    assert not list(refs(lake).glob("*.card.md")) and not list(refs(lake).glob("*.txt"))


def test_pack_rebuilds_old_cards_from_db_text(lake, conn, make_pdf, tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "in" / "20261007_ASPS_BH_y.pdf", [TXT])
    F.publish(conn, src, "BH")
    monkeypatch.setattr(C, "CARD_VERSION", C.CARD_VERSION + 1)
    monkeypatch.setattr(C, "card_text", lambda pages: "REBUILT")
    F.pack(conn, ["BH"])
    assert (refs(lake) / "2026-10-07_BROKER_ASPS_BH_y.card.md").read_text(encoding="utf-8").rstrip().endswith("REBUILT")
    assert conn.execute("select card_text, extract_version from research_papers").fetchone()[:] == ("REBUILT", C.CARD_VERSION)


def test_export_writes_broker_research_in_references_without_views(lake, conn, make_pdf, tmp_path, monkeypatch):
    import broker_export as X
    import common
    monkeypatch.setattr(F, "DATA_DIR", tmp_path / "data")
    src = make_pdf(tmp_path / "in" / "20991231_ASPS_BH_z.pdf", ["Rating BUY Target price THB250. " + TXT])
    F.publish(conn, src, "BH")
    broker_db.record_iaa(conn, "BH", [{"brokerName": "KS", "recommend": "BUY", "targetPrice": "245"}], "2026-10-20")
    F.export(conn, ["BH"])
    md = (refs(lake) / "broker_research.md").read_text(encoding="utf-8")
    assert md.startswith(X.BANNER.splitlines()[0]) and "ending `card.md`" in md
    assert "BUY" not in md.split("\n", 2)[2] and "245" not in md
    assert (tmp_path / "data" / "broker_digest.md").is_file()


def test_backfill_from_thstock_then_rerun_skips(lake, conn, make_pdf, tmp_path):
    src_dir = tmp_path / "Thstock" / "BH" / "paper"
    make_pdf(src_dir / "20261007_ASPS_BH_a.pdf", [TXT])
    make_pdf(src_dir / "20261008_ASPS_BH_b.pdf", [TXT + " other paper"])
    (src_dir / "20261008_ASPS_BH_b (1).pdf").write_bytes((src_dir / "20261008_ASPS_BH_b.pdf").read_bytes())
    F.backfill(conn, "BH", dry=True)
    assert not refs(lake).exists()                                    # dry run writes nothing
    F.backfill(conn, "BH")
    assert sorted(p.name for p in refs(lake).glob("*.pdf")) == ["2026-10-07_BROKER_ASPS_BH_a.pdf",
                                                                "2026-10-08_BROKER_ASPS_BH_b.pdf"]
    seen = []
    F.backfill(conn, "BH", log=seen.append)                           # second run: every file already handled
    assert seen == []


def test_db_lives_in_mydata_data():
    import common
    assert broker_db.default_db_path() == common.DATA_DIR / "broker_research.db"
