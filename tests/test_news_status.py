"""news_status: file name -> flag, twins collapse, flag stays lit until 'mark seen', baseline on first use,
News from set_news.db, IR waiting rows, 10 stocks per row. Uses a scratch data folder and lake."""
import csv
import sqlite3

import pytest

import common
import news_status as N


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(common, "LAKE", tmp_path / "lake")
    monkeypatch.setattr(common, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(common, "AUDIT", tmp_path / "logs" / "activity_audit.jsonl")
    (tmp_path / "data").mkdir()
    r = sqlite3.connect(tmp_path / "data" / "registry.db")
    r.execute("CREATE TABLE items(source_key TEXT PRIMARY KEY, sha256 TEXT, path TEXT, kind TEXT, ticker TEXT, first_seen TEXT)")
    r.commit()
    r.close()
    return tmp_path


def add_file(env, t, layer, name, when):
    p = env / "lake" / "TH" / t / layer / name
    r = sqlite3.connect(env / "data" / "registry.db")
    r.execute("INSERT INTO items VALUES (?,?,?,?,?,?)", (f"file:{name}|{t}", "x", str(p), layer, t, when))
    r.commit()
    r.close()


def set_baseline(when):
    c = N._seen_conn()
    c.execute("UPDATE meta SET v=? WHERE k='baseline'", (when,))
    c.commit()
    c.close()


@pytest.mark.parametrize("name, flag", [
    ("2026-11-12_FS_Q3-2569_statements.pdf", "FS"), ("2026-11-12_MDA_Q3-2569.pdf", "FS"),
    ("2026-03-30_One-Report_2568.pdf", "One"), ("2026-11-20_Oppday_Q3-2569.md", "Opp"),
    ("2026-05-01_JUMP-plus_Plan.pdf", "Jump+"), ("2026-11-12_BROKER_KS_BH.pdf", "Broker"),
    ("2026-11-16_THAIVI_digest-index.md", "ThaiVI"), ("2026-11-10_IR_deck.pdf", "IR"),
    ("2026-01-01_GURU_pop.md", "Other"), ("MANIFEST.md", None), ("broker_research.md", None),
    ("2026-11-12_BROKER_KS_BH.card.md", None)])
def test_flag_of(name, flag):
    assert N.flag_of(name) == flag


def test_first_use_counts_old_items_as_seen(env):
    add_file(env, "BH", "filings", "2026-11-12_FS_Q3-2569_statements.pdf", "2020-01-01T00:00:00")
    assert not N.flags_for(["BH"])["BH"]["FS"]


def test_flag_lit_until_mark_seen(env):
    set_baseline("2026-11-01T00:00:00")
    add_file(env, "BH", "filings", "2026-11-12_FS_Q3-2569_statements.pdf", "2026-11-21T09:05:00")
    add_file(env, "BH", "filings", "2026-11-12_FS_Q3-2569_statements.txt", "2026-11-21T09:05:01")   # twin -> same item
    add_file(env, "BH", "references", "2026-11-12_BROKER_KS_BH.pdf", "2026-11-21T09:06:00")
    b = N.flags_for(["BH"])["BH"]
    assert len(b["FS"]) == 1 and b["FS"][0]["path"].endswith(".pdf")
    assert len(b["Broker"]) == 1 and not b["Opp"]
    N.mark_seen("BH", "FS", when="2026-11-21T10:00:00")
    b = N.flags_for(["BH"])["BH"]
    assert not b["FS"] and b["Broker"]                       # only the seen flag clears
    add_file(env, "BH", "filings", "2026-11-12_MDA_Q3-2569.pdf", "2026-11-21T18:02:00")
    assert len(N.flags_for(["BH"])["BH"]["FS"]) == 1         # a newer file lights it again
    N.mark_seen("BH", when="2026-11-21T19:00:00")            # all flags
    assert not any(N.flags_for(["BH"])["BH"].values())


def test_thaivi_run_is_one_item_and_staged_files_skipped(env):
    set_baseline("2026-11-01T00:00:00")
    for n in ("posts.json", "digest-index.md", "combined.txt"):
        add_file(env, "BH", "references", f"2026-11-16_THAIVI_{n}", "2026-11-16T09:00:00")
    add_file(env, "BH", "_nlm_staged", "2026-11-12_FS_Q3-2569_statements.txt", "2026-11-16T09:00:00")
    add_file(env, "BH", "references/sub/_x", "2026-11-12_BROKER_A.pdf", "2026-11-16T09:00:00")
    b = N.flags_for(["BH"])["BH"]
    assert len(b["ThaiVI"]) == 1 and not b["FS"] and not b["Broker"]
    add_file(env, "BH", "references/broker_pdf", "2026-10-21_KS.txt", "2026-11-16T09:00:00")
    assert len(N.flags_for(["BH"])["BH"]["Broker"]) == 1 and not N.flags_for(["BH"])["BH"]["Other"]


def test_news_and_ir(env):
    set_baseline("2026-11-20T00:00:00")
    c = sqlite3.connect(env / "data" / "set_news.db")
    c.execute("CREATE TABLE news(id TEXT PRIMARY KEY, datetime TEXT, source TEXT, headline TEXT, url TEXT, lang TEXT, tag TEXT, raw TEXT)")
    c.execute("CREATE TABLE news_symbol(news_id TEXT, symbol TEXT, PRIMARY KEY(news_id, symbol))")
    c.executemany("INSERT INTO news VALUES (?,?,?,?,?,?,?,?)", [
        ("1", "2026-11-21T08:00:00+07:00", "BH", "Q3 results", "u1", "th", "", ""),
        ("2", "2026-11-19T08:00:00+07:00", "BH", "old", "u2", "th", "", "")])
    c.executemany("INSERT INTO news_symbol VALUES (?,?)", [("1", "BH"), ("2", "BH")])
    c.commit()
    c.close()
    plan = env / "data" / "ir_web" / "BH" / "plan.csv"
    plan.parent.mkdir(parents=True)
    with plan.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, ["status", "date", "url", "title_en", "title_th", "sha256"])
        w.writeheader()
        w.writerow({"status": "NEW", "date": "2026-11-20", "url": "http://x/a.pdf", "title_en": "Deck", "sha256": "a"})
        w.writerow({"status": "COPIED", "date": "2026-10-01", "url": "http://x/b.pdf", "title_en": "Old", "sha256": "b"})
    b = N.flags_for(["BH"])["BH"]
    assert [i["title"] for i in b["News"]] == ["Q3 results"]
    assert len(b["IR"]) == 1 and "waiting to apply" in b["IR"][0]["title"]
    N.mark_seen("BH", "IR", when="2999-01-01T00:00:00")
    assert not N.flags_for(["BH"])["BH"]["IR"]


def test_rows_of_ten():
    t = [f"S{i}" for i in range(40)]
    assert [len(r) for r in N.rows_of(t)] == [10, 10, 10, 10]
    assert [len(r) for r in N.rows_of(t[:49 - 9] + t[:9])] == [10, 10, 10, 10, 9]


def test_summary():
    assert N.summary({"BH": {"FS": [1], "News": []}, "XO": {"Broker": [1, 2]}}) == "BH FS 1, XO Broker 2"
