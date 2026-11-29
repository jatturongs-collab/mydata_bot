"""Test setup: a scratch lake / data / logs folder (never the real D:\\data_lake), Telegram off.
common.py reads MYDATA_LAKE / MYDATA_DATA / MYDATA_LOGS at import, so they are set before any script is imported."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

_BASE = Path(tempfile.mkdtemp(prefix="mydata_test_"))
os.environ["MYDATA_LAKE"] = str(_BASE / "lake")
os.environ["MYDATA_DATA"] = str(_BASE / "data")
os.environ["MYDATA_LOGS"] = str(_BASE / "logs")
os.environ["MYDATA_NO_NOTIFY"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import pymupdf  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    import broker_db
    c = broker_db.connect(tmp_path / "t.db")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def lake(tmp_path, monkeypatch):
    """A fresh lake + registry for one test; returns the lake root."""
    import common
    import fetch_broker
    import registry
    root = tmp_path / "lake"
    root.mkdir()
    monkeypatch.setattr(common, "LAKE", root)
    monkeypatch.setattr(fetch_broker, "LAKE", root)
    monkeypatch.setattr(common, "ETC", root / "etc")
    monkeypatch.setattr(common, "SECTORS_DIR", root / "etc" / "sectors")
    monkeypatch.setattr(common, "MIGRATION_DIR", root / "etc" / "_migration")
    monkeypatch.setattr(fetch_broker, "SECTORS_DIR", root / "etc" / "sectors")
    monkeypatch.setattr(registry, "DB", tmp_path / "registry.db")
    monkeypatch.setitem(common.CFG, "thstock_dir", str(tmp_path / "Thstock"))
    return root


@pytest.fixture
def make_pdf():
    def _make(path, pages):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = pymupdf.open()
        for text in pages:
            page = doc.new_page()
            page.insert_textbox(pymupdf.Rect(50, 72, 550, 780), text, fontsize=9)
        doc.save(str(path))
        doc.close()
        return path
    return _make
