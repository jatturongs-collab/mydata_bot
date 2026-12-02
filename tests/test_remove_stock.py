"""remove_stock: moves (never deletes) the lake / staging folders, clears registry rows, drops list lines."""
import json

import common
import registry
import remove_stock as rs


def test_remove_moves_folders_clears_registry_and_lists(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)          # lists live in <ROOT>/config, not the real ones
    monkeypatch.setattr(registry, "DB", tmp_path / "registry.db")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "holdlist.txt").write_text("AAA\nZZQ  # test\nBBB\n", encoding="utf-8")
    lake = common.ticker_dir("ZZQ")
    (lake / "filings").mkdir(parents=True)
    f = lake / "filings" / "2025-12-31_FS_FY-2568_statements.txt"
    f.write_text("x", encoding="utf-8")
    (common.DATA_DIR / "staging" / "ZZQ" / "set").mkdir(parents=True)
    registry.register("file:abc|ZZQ", f, "filing", "ZZQ", sha="abc")
    registry.register("file:def|AAA", tmp_path / "keep.txt", "filing", "AAA", sha="def")

    p = rs.plan("zzq")
    assert {k for k, _, _ in p["folders"]} == {"lake", "staging"}
    assert p["registry_items"] == 1 and p["lists"] == {"holdlist": 1}
    assert lake.is_dir()                                     # plan changes nothing

    dest = rs.apply("ZZQ", actor="TEST")
    assert not lake.exists() and (dest / "lake" / "filings" / f.name).is_file()      # moved, not deleted
    assert (dest / "staging" / "set").is_dir()
    saved = json.loads((dest / "registry_rows.json").read_text(encoding="utf-8"))
    assert [r["source_key"] for r in saved["items"]] == ["file:abc|ZZQ"]
    assert registry.find("file:abc|ZZQ") is None and registry.find("file:def|AAA")   # other stocks kept
    assert (tmp_path / "config" / "holdlist.txt").read_text(encoding="utf-8") == "AAA\nBBB\n"
    assert (tmp_path / "config" / "holdlist.bak").is_file()
    assert rs.apply("ZZQ") is None                           # second run: nothing left
