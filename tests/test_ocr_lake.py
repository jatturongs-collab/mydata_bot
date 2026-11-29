"""ocr_lake: which files need a .txt twin, create-only writes, OCR path (Tesseract faked), broker DB update."""
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import broker_db as brdb  # noqa: E402
import ocr_lake as O  # noqa: E402

TEXT = "Revenue grew 12% YoY on international patients; EBITDA margin 24.5%. " * 5


def _text_pdf(path):
    d = pymupdf.open()
    d.new_page().insert_text((50, 72), TEXT[:90])
    d.new_page().insert_text((50, 72), TEXT[90:180])
    d.save(path)


def _scan_pdf(path, png):
    d = pymupdf.open()
    d.new_page().insert_image(pymupdf.Rect(0, 0, 200, 200), filename=str(png))
    d.save(path)


def _png(path):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False)
    pix.clear_with(255)
    pix.save(str(path))


@pytest.fixture
def lake(tmp_path, monkeypatch):
    monkeypatch.setattr(O.common, "LAKE", tmp_path)
    refs = tmp_path / "TH" / "RJH" / "references"
    (refs / "guru" / "pop").mkdir(parents=True)
    (tmp_path / "TH" / "RJH" / "_nlm_staged").mkdir()
    _png(refs / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.jpg")
    _png(tmp_path / "TH" / "RJH" / "_nlm_staged" / "skip.png")              # '_' folder: never touched
    _text_pdf(refs / "2026-10-07_BROKER_PST_RJH.pdf")
    _scan_pdf(refs / "2026-09-02_BROKER_KS_KS_RJH_316009.pdf", refs / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.jpg")
    _text_pdf(refs / "2026-08-01_BROKER_ASPS_RJH.pdf")
    (refs / "2026-08-01_BROKER_ASPS_RJH.txt").write_text("already here", encoding="utf-8")
    return refs


def test_targets_and_kinds(lake):
    got = {p.name: k for p, k in O.targets(["RJH"])}
    assert got == {"2026-09-02_GURU_pop-Y2563-Q3.jpg": "image", "2026-10-07_BROKER_PST_RJH.pdf": "pdf-text",
                   "2026-09-02_BROKER_KS_KS_RJH_316009.pdf": "pdf-scan"}
    assert {p.name for p, _ in O.targets(["RJH"], kinds=("image",))} == {"2026-09-02_GURU_pop-Y2563-Q3.jpg"}


def test_dry_run_writes_nothing(lake, monkeypatch):
    monkeypatch.setattr(O, "ocr_status", lambda: (None, None, "no tesseract"))
    assert O.main(["RJH"]) == 0
    assert not (lake / "2026-10-07_BROKER_PST_RJH.txt").exists()


def test_apply_without_tesseract_does_text_pdfs_only(lake, monkeypatch):
    monkeypatch.setattr(O, "ocr_status", lambda: (None, None, "no tesseract"))
    monkeypatch.setattr(O, "update_broker", lambda *a, **k: False)
    import rebuild_index
    monkeypatch.setattr(rebuild_index, "refresh", lambda *a, **k: [])
    import fetch_broker
    monkeypatch.setattr(fetch_broker, "export", lambda *a, **k: None)
    monkeypatch.setattr(brdb, "connect", lambda *a, **k: type("C", (), {"close": lambda s: None})())
    assert O.main(["RJH", "--apply"]) == 0
    twin = (lake / "2026-10-07_BROKER_PST_RJH.txt").read_text(encoding="utf-8")
    assert twin.startswith("<!-- text from the PDF text layer") and "<!-- page 2 -->" in twin
    assert not (lake / "2026-09-02_BROKER_KS_KS_RJH_316009.txt").exists()        # needs tesseract
    assert (lake / "2026-08-01_BROKER_ASPS_RJH.txt").read_text(encoding="utf-8") == "already here"   # create-only


def test_ocr_twins_with_fake_tesseract(lake, monkeypatch):
    monkeypatch.setattr(O, "_ocr_png", lambda cmd, langs, png: "รายได้เพิ่มขึ้น 12% EBITDA 24.5%")
    monkeypatch.setattr(O, "update_broker", lambda *a, **k: False)
    st, n = O.make_twin(lake / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.jpg", "image", "tess", "tha+eng")
    assert st == "new" and n > 0
    t = (lake / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.txt").read_text(encoding="utf-8")
    assert "OCR text of an image" in t and "รายได้" in t
    st, _ = O.make_twin(lake / "2026-09-02_BROKER_KS_KS_RJH_316009.pdf", "pdf-scan", "tess", "tha+eng")
    assert st == "new"
    assert "OCR text of a scanned PDF" in (lake / "2026-09-02_BROKER_KS_KS_RJH_316009.txt").read_text(encoding="utf-8")
    assert O.make_twin(lake / "2026-09-02_BROKER_KS_KS_RJH_316009.pdf", "pdf-scan", "tess", "tha+eng")[0] == "exists"


def test_ocr_finding_no_text_writes_nothing(lake, monkeypatch):
    monkeypatch.setattr(O, "_ocr_png", lambda cmd, langs, png: "  ")
    assert O.make_twin(lake / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.jpg", "image", "t", "eng") == ("empty", 0)
    assert not (lake / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.txt").exists()


def test_update_broker_scan_row(lake, tmp_path, monkeypatch):
    conn = brdb.connect(tmp_path / "b.db")
    pdf = lake / "2026-09-02_BROKER_KS_KS_RJH_316009.pdf"
    pid, _ = brdb.upsert_paper(conn, {"file_hash": "h|RJH", "file_name": pdf.name,
                                      "rel_path": pdf.relative_to(tmp_path).as_posix(), "scope": "ticker",
                                      "tickers": ["RJH"], "broker": "KS", "publish_date": "2026-09-02",
                                      "status": "scan", "text_from": "none", "n_pages": 1, "n_chars": 0}, [""])
    conn.close()
    real = brdb.connect
    monkeypatch.setattr(brdb, "connect", lambda *a, **k: real(tmp_path / "b.db"))
    pages = ["บทวิเคราะห์ RJH รายได้ไตรมาส 3 เพิ่มขึ้น กำไรสุทธิ 120 ล้านบาท " * 10]
    assert O.update_broker(pdf, pages, "ocr", log=lambda m: None) is True
    c2 = real(tmp_path / "b.db")
    row = c2.execute("SELECT status, text_from, n_chars FROM research_papers WHERE paper_id=?", (pid,)).fetchone()
    assert (row["status"], row["text_from"]) == ("ok", "ocr") and row["n_chars"] > 100
    assert c2.execute("SELECT text FROM paper_pages WHERE paper_id=?", (pid,)).fetchone()[0].startswith("บทวิเคราะห์")
    card = (lake / "2026-09-02_BROKER_KS_KS_RJH_316009.card.md").read_text(encoding="utf-8")
    assert "text by OCR" in card
    c2.close()


def test_twin_for_one_file(lake, monkeypatch):
    monkeypatch.setattr(O, "ocr_status", lambda: (None, None, "no tesseract"))
    monkeypatch.setattr(O, "update_broker", lambda *a, **k: False)
    pdf = lake / "2026-10-07_BROKER_PST_RJH.pdf"
    assert O.twin_for(pdf) == "new"
    assert pdf.with_suffix(".txt").is_file()
    assert O.twin_for(pdf) == "exists"
    img = lake / "guru" / "pop" / "2026-09-02_GURU_pop-Y2563-Q3.jpg"
    assert O.twin_for(img) == "needs tesseract" and not img.with_suffix(".txt").exists()
    note = lake / "x.md"
    note.write_text("text", encoding="utf-8")
    assert O.twin_for(note) == "not needed"
