"""rebuild_index.classify: roles, text twins, duplicates, unresolved _vN, owner overrides."""
import rebuild_index as R


def f(folder, file, sha):
    return {"folder": folder, "file": file, "sha256": sha}


def by(files):
    return {x["folder"] + "/" + x["file"]: x for x in files}


def test_twins_duplicates_versions():
    files = [
        f("filings", "2026-11-13_MDA_Q3-2569.pdf", "a"), f("filings", "2026-11-13_MDA_Q3-2569.txt", "at"),
        f("filings", "2026-11-13_MDA_Q3-2569_v2.pdf", "b"), f("filings", "2026-11-13_MDA_Q3-2569_v2.txt", "bt"),
        f("filings", "2022-12-31_FS_FY-2565_notes.doc", "c"), f("filings", "2022-12-31_FS_FY-2565_notes.docx", "d"),
        f("filings", "2022-12-31_FS_FY-2565_notes.txt", "n"), f("filings", "2022-12-31_FS_FY-2565_notes_v2.txt", "n"),
        f("references", "2026-09-02_BROKER_KS_x.pdf", "k"),
        f("references", "2026-09-02_BROKER_INVX_y.pdf", "i"), f("references", "2026-09-02_BROKER_INVX_y.txt", "it"),
        f("references", "2026-09-02_BROKER_INVX_y.card.md", "ic"),
        f("references", "oppday_text/2026-11-16_11988.txt", "o"),
        f("transcripts", "2026-11-16_Oppday_Q3-2569.md", "t"),
    ]
    m = by(R.classify(files))
    assert m["filings/2026-11-13_MDA_Q3-2569.txt"]["role"] == "text-twin"
    assert m["filings/2026-11-13_MDA_Q3-2569.pdf"]["txt"] == "yes"
    assert m["filings/2026-11-13_MDA_Q3-2569.pdf"]["status"] == "unresolved"
    assert m["filings/2026-11-13_MDA_Q3-2569_v2.txt"]["status"] == "unresolved"       # twin follows its PDF
    assert m["filings/2022-12-31_FS_FY-2565_notes_v2.txt"]["status"] == "duplicate"
    assert m["filings/2022-12-31_FS_FY-2565_notes_v2.txt"]["duplicate_of"] == "filings/2022-12-31_FS_FY-2565_notes.txt"
    assert m["filings/2022-12-31_FS_FY-2565_notes.txt"]["status"] == "canonical"
    assert "," in m["filings/2022-12-31_FS_FY-2565_notes.txt"]["of"]                    # .doc and .docx
    assert m["references/2026-09-02_BROKER_KS_x.pdf"]["txt"] == "no"
    assert m["references/2026-09-02_BROKER_INVX_y.card.md"]["role"] == "card"
    o = m["references/oppday_text/2026-11-16_11988.txt"]
    assert o["role"] == "derived" and o["of"] == "transcripts/2026-11-16_Oppday_Q3-2569.md"


def test_override_resolves_versions_and_twin_follows():
    files = [f("filings", "X_MDA_Q3-2569.pdf", "a"), f("filings", "X_MDA_Q3-2569_v2.pdf", "b"),
             f("filings", "X_MDA_Q3-2569_v2.txt", "bt")]
    ov = {"filings/X_MDA_Q3-2569_v2.pdf": {"status": "canonical", "lang": "en", "note": "English"},
          "filings/X_MDA_Q3-2569.pdf": {"status": "canonical"}}
    m = by(R.classify(files, ov))
    assert m["filings/X_MDA_Q3-2569_v2.pdf"]["status"] == "canonical"
    assert m["filings/X_MDA_Q3-2569_v2.txt"]["lang"] == "en"
    assert m["filings/X_MDA_Q3-2569.pdf"]["status"] == "canonical"


def test_lang_from_name():
    m = by(R.classify([f("filings", "2026-03-23_One-Report_2568_en.pdf", "a"),
                       f("filings", "2023-03-31_One-Report_2565_structure-en.pdf", "b")]))
    assert all(x["lang"] == "en" for x in m.values())


def test_oppday_event_date_from_transcript():
    files = [dict(f("transcripts", "2026-11-15_Oppday_Q3-2569_slides.pdf", "s"), type="Oppday", period="Q3-2569", date="2026-11-15"),
             dict(f("transcripts", "2026-11-15_Oppday_Q3-2569_slides.txt", "st"), type="Oppday", period="Q3-2569", date="2026-11-15"),
             dict(f("transcripts", "2026-11-16_Oppday_Q3-2569_transcript.md", "t"), type="Oppday", period="Q3-2569", date="2026-11-16")]
    m = by(R.classify(files))
    assert m["transcripts/2026-11-15_Oppday_Q3-2569_slides.pdf"]["event_date"] == "2026-11-16"
    assert "event date 2026-11-16" in m["transcripts/2026-11-15_Oppday_Q3-2569_slides.pdf"]["note"]
    assert m["transcripts/2026-11-16_Oppday_Q3-2569_transcript.md"]["note"] == ""


def test_page1_quarters_forms():
    assert R.page1_quarters("Analyst Presentation\n1Q 2025 results\n28 April 2025") == {(1, 2025)}
    assert R.page1_quarters("Q3/2026 earnings") == {(3, 2026)}
    assert R.page1_quarters("รายงานความคืบหน้า ประจำไตรมาสที่ 2 ปี 2569") == {(2, 2026)}
    assert R.page1_quarters("Second quarter 2026") == {(2, 2026)}
    assert R.page1_quarters("Bumrungrad Hospital") == set()


def test_wrong_quarter_flagged_but_override_wins():
    def deck(name, sha, cover):
        return [dict(f("transcripts", name + ".pdf", sha), period="Q2-2568"),
                dict(f("transcripts", name + ".txt", sha + "t"), text=cover)]
    files = deck("2025-08-26_Oppday_Q2-2568_slides", "a", "1Q 2025 results") + \
        deck("2025-08-26_Oppday_Q2-2568_slides_v2", "b", "2Q 2025 results")
    m = by(R.classify(files))
    assert m["transcripts/2025-08-26_Oppday_Q2-2568_slides.pdf"]["status"] == "wrong-quarter"
    assert "page 1 says Q1/2025" in m["transcripts/2025-08-26_Oppday_Q2-2568_slides.pdf"]["note"]
    assert m["transcripts/2025-08-26_Oppday_Q2-2568_slides_v2.pdf"]["status"] == "unresolved"
    files = deck("X_Oppday_Q2-2568_slides", "a", "1Q 2025 results")
    m = by(R.classify(files, {"transcripts/X_Oppday_Q2-2568_slides.pdf": {"status": "misfiled"}}))
    assert m["transcripts/X_Oppday_Q2-2568_slides.pdf"]["status"] == "misfiled"


def test_full_year_cover_counts_as_q4():
    cover = "INVESTOR PRESENTATION\n2024\nOpportunity Day Presentation Q2/2023 (21 August 2023)\nPage 1"
    assert (4, 2024) in R.page1_quarters(cover)                     # RPH: stale subtitle, real year heading
    assert (4, 2023) in R.page1_quarters("INVESTOR PRESENTATION\nFY2023\n")
    assert (2, 2023) in R.page1_quarters("MEGA Lifesciences Public Company LimitedHalf Year\n2023\nSET Opportunity Day")
