"""Routing decided 2026-11-20: opinion / own notes / company visits -> references (never packed);
company voice (AGM, IR, webcast, JUMP+) -> transcripts (packed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import naming  # noqa: E402


def test_references_routes():
    assert naming.folder_for("CV") == "references/cv"
    assert naming.folder_for("MYSELF") == "references/myself"
    assert naming.folder_for("THAIVI-deepdive") == "references/thaivi_deepdive"
    assert naming.folder_for("GURU") == "references/guru"


def test_transcript_routes():
    assert naming.folder_for("AGM") == "transcripts"
    assert naming.folder_for("IR") == "transcripts"
    assert naming.folder_for("JUMP-plus") == "transcripts"
    assert naming.folder_for("VIDEO", management=True) == "transcripts"
    assert naming.folder_for("VIDEO") == "references"


def test_new_types_make_names():
    assert naming.make_name("2026-11-20", "MYSELF", slug="ipd-note", ext="md") == "2026-11-20_MYSELF_ipd-note.md"
    assert naming.make_name("2026-11-20", "THAIVI-deepdive", slug="pop", ext="txt") == \
        "2026-11-20_THAIVI-deepdive_pop.txt"
