"""fetch_thai_customs --series htech: lake CSV naming, columns, never-overwrite. No network."""
import csv

import fetch_thai_customs as ftc


def _rows():
    base = {"flow": "EXPORT", "partner_code": "0", "value_usd": None, "quantity": 1.0, "qty_unit": "C62",
            "source": "MOC", "source_url": ftc.MOC_EXPORT_PAGE, "fetched_at": "2026-12-01T10:00:00"}
    return [dict(base, month="2025-10", hs_code="84717020", hs_level=8, value_thb=1.0),
            dict(base, month="2026-10", hs_code="84717020", hs_level=8, value_thb=2.0),
            dict(base, month="2026-05", hs_code="847170", hs_level=6, value_thb=None, value_usd=5.0, source="COMTRADE")]


def test_write_leading_csvs(tmp_path, monkeypatch):
    monkeypatch.setattr(ftc, "ticker_dir", lambda t, market="TH": tmp_path / t)
    written, skipped = ftc.write_leading_csvs("HTECH", _rows())
    names = sorted(p.name for p in written)
    assert names == ["2026-05-31_LEADING_customs-hs847170.csv", "2026-10-31_LEADING_customs-hs84717020.csv"]
    assert all(p.parent == tmp_path / "HTECH" / "references" / "leading" for p in written)
    with written[0].open(encoding="utf-8") as f:
        assert next(csv.reader(f)) == ftc.LEADING_COLS
    before = {p: p.read_bytes() for p in written}
    w2, s2 = ftc.write_leading_csvs("HTECH", _rows())                # second run: skip, never overwrite
    assert w2 == [] and sorted(s2) == sorted(written)
    assert all(p.read_bytes() == b for p, b in before.items())
