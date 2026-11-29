"""ThaiVI offline tests: parsing, author levels, SQLite (no duplicates, likes never drop, shifted posts), outputs per level,
lake option B (new-posts + monthly full set, never overwrite), page selection, targets, seeding, run lock."""
import json
import os
from argparse import Namespace
from pathlib import Path

import pytest

import common
import fetch_thaivi as F
import thaivi_db as tdb

PAGE = """somebody
VI Member
โพสต์: 1,234
ผู้ติดตาม: 5
ติดตาม
Re: BH
โพสต์ที่ 101
รายงาน
พฤหัสฯ. ก.ค. 03, 2025 12:51 pm | 2 คอมเมนต์ | 7 ไลค์
ไตรมาสนี้คนไข้ต่างชาติกลับมา
แชร์
IndyVI
News
โพสต์: 99,999
ผู้ติดตาม: 1
ติดตาม
Re: BH
โพสต์ที่ 102
รายงาน
ศุกร์. ก.ค. 04, 2025 8:05 am | 0 คอมเมนต์ | 50 ไลค์
ข่าว: BH รายงานผลประกอบการ
แชร์
"""

LEVELS_TXT = """# test
[L1]
pop5888
[L3]
firstee
POP5888
[SKIP]
IndyVI
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    lake, cache = tmp_path / "lake", tmp_path / "cache"
    monkeypatch.setattr(common, "LAKE", lake)
    monkeypatch.setattr(F, "CACHE_ROOT", cache)
    monkeypatch.setattr(F, "LOCK_FILE", cache / "run.lock")
    monkeypatch.setattr(F, "STOP_FILE", cache / "STOP")
    lv = tmp_path / "authors.txt"
    lv.write_text(LEVELS_TXT, encoding="utf-8")
    monkeypatch.setattr(tdb, "AUTHORS_FILE", lv)
    monkeypatch.setattr(tdb, "DB", tmp_path / "thaivi.db")
    return lake, cache


def P(num, author="somebody", likes=0, content="text", dt="2026-11-01T10:00", board_id=None, page=1):
    d = {"page": page, "post_num": num, "author": author, "role": "", "date": "", "datetime": dt,
         "likes": likes, "comments": 0, "content": content}
    if board_id:
        d["board_id"] = board_id
    return d


TOPIC = {"topic_id": "53670", "title": "BH", "base_url": "https://board.thaivi.org/viewtopic.php?t=53670", "total_pages": 1}


def test_parse_posts():
    posts = F.parse_posts(PAGE, 4)
    assert [p["post_num"] for p in posts] == [101, 102]
    p = posts[0]
    assert (p["author"], p["likes"], p["comments"], p["datetime"]) == ("somebody", 7, 2, "2025-07-03T12:51")
    assert p["content"] == "ไตรมาสนี้คนไข้ต่างชาติกลับมา" and p["page"] == 4
    assert posts[1]["datetime"] == "2025-07-04T08:05"


def test_levels_first_section_wins_and_case(env):
    lv = tdb.load_levels()
    assert lv == {"pop5888": "L1", "firstee": "L3", "indyvi": "SKIP"}
    assert tdb.level_of("Pop5888", lv) == "L1" and tdb.level_of("someone", lv) == "L4"


def test_real_authors_file_parses():
    lv = tdb.load_levels(common.ROOT / "config" / "thaivi_authors.txt")
    assert lv["a445838"] == "L1" and lv["ampare"] == "L1" and lv["ohm150"] == "L1"
    assert lv["firstee"] == "L3" and lv["thai vi officer"] == "L3" and lv["บั๊กโจ้"] == "SKIP"
    assert "a458838" not in lv
    assert sum(v == "L3" for v in lv.values()) == 36


def test_upsert_no_duplicates_and_likes_never_drop(env):
    c = tdb.connect()
    new = tdb.upsert_posts(c, "BH", TOPIC, [P(1, likes=5), P(2)])
    assert [p["post_num"] for p in new] == [1, 2]
    new = tdb.upsert_posts(c, "BH", TOPIC, [P(1, likes=0), P(2, likes=3), P(3)])   # 0 = a missed reading
    assert [p["post_num"] for p in new] == [3]
    rows = {r["post_num"]: r["likes"] for r in c.execute("SELECT post_num, likes FROM posts")}
    assert rows == {1: 5, 2: 3, 3: 0}
    assert c.execute("SELECT COUNT(*) FROM likes_history").fetchone()[0] == 2      # 1:5 and 2:3 only


def test_upsert_board_id_filled_later_and_shift(env):
    c = tdb.connect()
    tdb.upsert_posts(c, "BH", TOPIC, [P(1, content="a"), P(2, content="b"), P(3, content="c")])   # backfill: no ids
    new = tdb.upsert_posts(c, "BH", TOPIC, [P(1, content="a", board_id=11), P(2, content="b", board_id=12),
                                            P(3, content="c", board_id=13)])
    assert new == []
    # post #2 deleted on the board: 13 moves to #2, a brand-new post 14 becomes #3
    new = tdb.upsert_posts(c, "BH", TOPIC, [P(1, content="a", board_id=11), P(2, content="c", board_id=13),
                                            P(3, content="d", board_id=14)])
    assert [p["board_id"] for p in new] == [14]
    rows = [tuple(r) for r in c.execute("SELECT post_num, board_id, content FROM posts ORDER BY post_num")]
    assert rows == [(1, 11, "a"), (2, 13, "c"), (3, 14, "d")]


def test_query_levels_search_and_skip(env):
    c = tdb.connect()
    tdb.upsert_posts(c, "BH", TOPIC, [P(1, "pop5888", content="คนไข้ต่างชาติกลับมา", dt="2026-11-02T09:00"),
                                      P(2, "firstee", content="ประกันสังคม ดีขึ้น", dt="2026-11-03T09:00"),
                                      P(3, "IndyVI", content="ข่าว ประกันสังคม"), P(4, "joe", content="hello")])
    assert [p["author"] for p in tdb.query(c, level="L1")] == ["pop5888"]
    assert [p["author"] for p in tdb.query(c, level="L3")] == ["firstee"]
    assert [p["author"] for p in tdb.query(c, level="L4")] == ["joe"]
    assert [p["author"] for p in tdb.query(c, text="ประกันสังคม")] == ["firstee"]        # SKIP left out
    assert [p["author"] for p in tdb.query(c, text="ต่างชาติ", since="2026-11-01")] == ["pop5888"]
    assert tdb.query(c, author="FIRSTEE")[0]["level"] == "L3"
    assert "viewtopic.php?t=53670" in tdb.fmt_post(tdb.query(c, author="joe")[0])


def _fill_cache(T="BH", text=PAGE):
    d = F.cache_dir(T)
    d.mkdir(parents=True, exist_ok=True)
    posts = F.parse_posts(text, 1)
    posts[0]["author"] = "pop5888"
    pages = [{"page": 1, "url": "u", "text": text, "chars": len(text), "txt_file": f"{T}_Page_001.txt", "posts": len(posts)}]
    meta = {**TOPIC, "stock": T, "cached_pages": [1], "failed_pages": [], "fetched_at": "2026-11-16T10:00:00"}
    F.write_outputs(T, d, meta, pages, posts, tdb.load_levels())
    F.run_digest(d, quiet=True)
    return d, meta, posts


def test_manifest_has_level_tables_and_skip_left_out(env):
    d, _, _ = _fill_cache()
    m = (d / F.MANIFEST_FILENAME).read_text(encoding="utf-8")
    for key in ("L1", "L3", "L4", "ALL"):
        assert tdb.LEVEL_LABEL[key] in m
    assert m.count("### Top 5 นักลงทุนที่ได้ Like รวมสูงสุด") == 2              # L1 + Overall (L3/L4 empty here)
    tables = m.split("## รายการหน้า")[0]
    assert "pop5888" in tables and "IndyVI" not in tables
    assert json.loads(F.posts_file("BH").read_text(encoding="utf-8"))["post_count"] == 2   # SKIP kept in data
    lvl = (d / F.LEVELS_FILENAME).read_text(encoding="utf-8")
    assert "ไตรมาสนี้คนไข้ต่างชาติกลับมา" in lvl and "IndyVI" not in lvl


def test_new_posts_markdown_by_level(env):
    lv = tdb.load_levels()
    md = F.new_posts_markdown("BH", {**TOPIC}, [P(5, "joe", content="J"), P(6, "pop5888", content="POP", board_id=99),
                                                 P(7, "IndyVI", content="NEWS")], lv, "2026-11-16")
    assert md.index("POP") < md.index("J") and "NEWS" not in md and "🚫 ไม่แสดง 1" in md
    assert "viewtopic.php?p=99#p99" in md


def test_lake_option_b(env):
    lake, _ = env
    _, meta, posts = _fill_cache()
    refs = lake / "TH" / "BH" / "references"
    lv = tdb.load_levels()
    # first load of a stock: full set only (no huge new-posts file)
    w = F.lake_outputs("BH", {"new": posts, "first_load": True, "meta": meta, "levels": lv}, day="2026-11-16")
    names = sorted(p.name for p in w)
    assert "2026-11-16_THAIVI_posts.json" in names and "2026-11-16_THAIVI_digest-levels.md" in names
    assert not any("new-posts" in n for n in names) and len(names) == 8
    # same month, new posts: only the new-posts file
    w = F.lake_outputs("BH", {"new": [P(9, "joe")], "first_load": False, "meta": meta, "levels": lv}, day="2026-11-20")
    assert [p.name for p in w] == ["2026-11-20_THAIVI_new-posts.md"]
    w = F.lake_outputs("BH", {"new": [P(10, "joe")], "first_load": False, "meta": meta, "levels": lv}, day="2026-11-20")
    assert [p.name for p in w] == ["2026-11-20_THAIVI_new-posts_v2.md"]
    # nothing new: nothing written
    assert F.lake_outputs("BH", {"new": [], "meta": meta, "levels": lv}, day="2026-11-21") == []
    # new month: full set again (+ new posts)
    w = F.lake_outputs("BH", {"new": [P(11, "joe")], "first_load": False, "meta": meta, "levels": lv}, day="2026-12-01")
    assert "2026-12-01_THAIVI_new-posts.md" in {p.name for p in w} and "2026-12-01_THAIVI_posts.json" in {p.name for p in w}
    assert (refs / "2026-11-20_THAIVI_new-posts.md").read_text(encoding="utf-8").count("### #9") == 1


def test_full_set_never_overwrites(env):
    lake, _ = env
    _fill_cache()
    refs = lake / "TH" / "BH" / "references"
    refs.mkdir(parents=True)
    (refs / "2026-11-16_THAIVI_combined.txt").write_text("keep me", encoding="utf-8")
    out = F.export_snapshot("BH", "2026-11-16")            # one name taken -> the whole set moves to _v2
    assert all("_v2" in p.name for p in out)
    assert (refs / "2026-11-16_THAIVI_combined.txt").read_text(encoding="utf-8") == "keep me"


def test_pick_start_page():
    assert F.pick_start_page(41, []) == 1                          # short thread: all of it
    assert F.pick_start_page(120, []) == 71                        # first fetch: latest 50
    assert F.pick_start_page(120, list(range(71, 121))) == 71      # all cached: reuse, only the last page re-read
    assert F.pick_start_page(200, list(range(1, 60))) == 59        # long gap: carry on from the last cached page
    assert F.pick_start_page(200, [], pages=10) == 191
    assert F.pick_start_page(200, [150], fetch_all=True) == 1


def test_read_saved_ids(tmp_path):
    f = tmp_path / "BH_Page_041.txt"
    f.write_text("URL: u\nTOPIC: BH\nPAGE: 41 / 41\nPOST_IDS: 1201=2038924 1202=2038930\n" + "=" * 60 + "\n\nbody", encoding="utf-8")
    assert F.read_saved_ids(f) == {1201: 2038924, 1202: 2038930}
    assert F.read_saved_page(f) == "body"


def test_targets_split_blacklist_and_lists(monkeypatch):
    monkeypatch.setattr(F, "blacklist", lambda: {"BAD"})
    a = Namespace(tickers=["bh,BAD", "cpall, vih", "BH"])
    assert F.pick_targets(a) == (["BH", "CPALL", "VIH"], "multiple")
    assert F.pick_targets(Namespace(tickers=["BH.CPALL"]))[0] == ["BH.CPALL"]   # a dot no longer splits
    assert F.pick_targets(Namespace(tickers=["bh"])) == (["BH"], "single")
    monkeypatch.setattr(common, "read_list", lambda name: {"holdlist": ["BH", "BAD", "XO"]}.get(name, []))
    assert F.pick_targets(Namespace(tickers=[], holdlist=True)) == (["BH", "XO"], "holdlist")


def test_seed_from_thstock_renames_and_is_read_only(env, tmp_path):
    old = tmp_path / "Thstock" / "BH" / "fetch_thaivi"
    old.mkdir(parents=True)
    (old / "bh_Page_001.txt").write_text(PAGE, encoding="utf-8")
    (old / "bh_posts_data.json").write_text('{"posts": []}', encoding="utf-8")
    (old / "MANIFEST_thaivi.md").write_text("x", encoding="utf-8")
    assert F.seed_from_thstock("BH", thstock=tmp_path / "Thstock") == 2
    names = {p.name for p in F.cache_dir("BH").iterdir()}
    assert {"BH_Page_001.txt", "BH_posts_data.json"} <= names and "MANIFEST_thaivi.md" not in names
    assert sorted(p.name for p in old.iterdir()) == ["MANIFEST_thaivi.md", "bh_Page_001.txt", "bh_posts_data.json"]
    assert F.seed_from_thstock("BH", thstock=tmp_path / "Thstock") == 0


def test_backfill_from_cache_json(env):
    d = F.cache_dir("BH")
    d.mkdir(parents=True)
    F.posts_file("BH").write_text(json.dumps({**TOPIC, "fetched_at": "2026-11-02T17:36:14",
                                              "posts": [P(1, "pop5888"), P(2, "joe")]}), encoding="utf-8")
    (d / "BH_Page_001.txt").write_text("x", encoding="utf-8")       # cache already seeded: no Thstock copy
    assert tdb.backfill(["BH"]) == {"BH": 2}
    assert tdb.backfill(["BH"]) == {"BH": 0}                         # running it again adds nothing
    c = tdb.connect()
    assert c.execute("SELECT first_seen FROM posts WHERE post_num=1").fetchone()[0] == "2026-11-02T17:36:14"


def test_run_lock_and_stop(env):
    assert F.acquire_lock() and F.running_pid() == os.getpid()
    assert not F.acquire_lock()                                     # one run at a time
    F.request_stop()
    assert F.STOP_FILE.exists()
    F.release_lock()
    assert F.running_pid() is None
    F.LOCK_FILE.write_text("999999 2026-01-01", encoding="utf-8")   # left by a crashed run
    assert F.running_pid() is None and F.acquire_lock() and not F.STOP_FILE.exists()
    F.release_lock()


def test_run_tracking(env):
    c = tdb.connect()
    rid = tdb.start_run(c, "TEST", "holdlist", 2)
    tdb.item_start(c, rid, "BH")
    tdb.item_done(c, rid, "BH", "SUCCESS", 1, 100, 3, 1, 1, 1)
    tdb.finish_run(c, rid, "SUCCESS")
    run, items = tdb.last_run(c)
    assert run["status"] == "SUCCESS" and items[0]["new_posts"] == 3 and items[0]["ticker"] == "BH"


REAL = Path(common.CFG["thstock_dir"]) / "BH" / "fetch_thaivi" / "bh_Page_041.txt"


@pytest.mark.skipif(not REAL.is_file(), reason="BH example page not on this machine")
def test_parse_real_bh_page():
    posts = F.parse_posts(F.read_saved_page(REAL), 41)
    assert len(posts) >= 1 and all(p["author"] for p in posts) and all(p["datetime"] for p in posts)
