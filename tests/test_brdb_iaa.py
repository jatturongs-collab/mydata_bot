import broker_db as brdb

E = lambda b, rec="BUY", tp="45.00", upd="2026-10-01", url=None, an="A": {
    "brokerName": b, "analystName": an, "recommend": rec, "targetPrice": tp, "lastUpdateDate": upd, "lastResearchURL": url}


def rows(conn, t="BH"):
    return [dict(r) for r in conn.execute("select * from iaa_consensus_history where ticker=? order by id", (t,))]


def test_first_snapshot_keeps_brokers_without_pdf(conn):
    r = brdb.record_iaa(conn, "bh", [E("KS", url="https://x/a.pdf"), E("ASPS", url=None)], "2026-10-20")
    assert r == {"new": 2, "changed": 0, "unchanged": 0, "skipped": 0, "gone": 0}
    assert {x["broker"] for x in rows(conn)} == {"KS", "ASPS"}
    assert rows(conn)[0]["target_price"] == 45.0


def test_same_values_next_day_only_moves_last_seen(conn):
    brdb.record_iaa(conn, "BH", [E("KS")], "2026-10-20")
    r = brdb.record_iaa(conn, "BH", [E("KS")], "2026-10-21")
    assert r["unchanged"] == 1 and len(rows(conn)) == 1
    assert rows(conn)[0]["first_seen"] == "2026-10-20" and rows(conn)[0]["last_seen"] == "2026-10-21"


def test_tp_change_adds_row(conn):
    brdb.record_iaa(conn, "BH", [E("KS", tp="45")], "2026-10-20")
    r = brdb.record_iaa(conn, "BH", [E("KS", tp="48.5")], "2026-10-21")
    assert r["changed"] == 1 and [x["target_price"] for x in rows(conn)] == [45.0, 48.5]


def test_duplicate_broker_in_one_snapshot_last_wins_and_stable(conn):
    snap = [E("KS", tp="45"), E("KS", tp="46")]
    brdb.record_iaa(conn, "BH", snap, "2026-10-20")
    r = brdb.record_iaa(conn, "BH", snap, "2026-10-21")
    assert len(rows(conn)) == 1 and rows(conn)[0]["target_price"] == 46.0 and r["unchanged"] == 1


def test_entry_without_broker_skipped(conn):
    assert brdb.record_iaa(conn, "BH", [{"recommend": "BUY"}], "2026-10-20")["skipped"] == 1


def test_v_iaa_current_drops_broker_missing_from_latest_snapshot(conn):
    brdb.record_iaa(conn, "BH", [E("KS"), E("ASPS")], "2026-10-20")
    brdb.record_iaa(conn, "BH", [E("KS")], "2026-10-21")
    assert [r["broker"] for r in conn.execute("select broker from v_iaa_current where ticker='BH'")] == ["KS"]


def test_empty_snapshot_marks_nothing_gone(conn):
    brdb.record_iaa(conn, "BH", [E("KS")], "2026-10-20")
    assert brdb.record_iaa(conn, "BH", [], "2026-10-21") == {"new": 0, "changed": 0, "unchanged": 0, "skipped": 0, "gone": 0}
    assert rows(conn)[0]["gone_since"] is None


def test_gone_then_back(conn):
    brdb.record_iaa(conn, "BH", [E("KS"), E("ASPS")], "2026-10-20")
    assert brdb.record_iaa(conn, "BH", [E("KS")], "2026-10-21")["gone"] == 1
    assert brdb.record_iaa(conn, "BH", [E("KS"), E("ASPS")], "2026-10-22")["new"] == 1
    assert [r["gone_since"] for r in rows(conn) if r["broker"] == "ASPS"] == ["2026-10-21", None]


def test_summary_upsert(conn):
    s = {"total_coverage": 8, "buy_count": 6, "hold_count": 2, "sell_count": 0, "last_price": 170.5,
         "median_target_price": 210, "average_target_price": "205.25"}
    brdb.record_iaa_summary(conn, "BH", s, "2026-10-20")
    brdb.record_iaa_summary(conn, "BH", {**s, "buy_count": 7}, "2026-10-20")
    row = conn.execute("select * from iaa_summary_history").fetchall()
    assert len(row) == 1 and row[0]["buy"] == 7 and row[0]["average_tp"] == 205.25
