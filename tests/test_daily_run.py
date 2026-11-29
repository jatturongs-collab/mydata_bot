"""daily_run: step plan from the queue, IR only as dry run, a failed step does not stop the rest, one run at a time,
last_run.json + audit line. Nothing is fetched (fake runner)."""
import json
import os

import pytest

import common
import daily_run as D


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(common, "AUDIT", tmp_path / "logs" / "a.jsonl")
    monkeypatch.setattr(common, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(D, "RUN_DIR", tmp_path / "data" / "daily_run")
    monkeypatch.setattr(D, "LOCK", tmp_path / "data" / "daily_run" / "run.lock")
    monkeypatch.setattr(D, "LAST", tmp_path / "data" / "daily_run" / "last_run.json")
    monkeypatch.setattr(common, "queue", lambda: ["BH", "TASCO"])
    monkeypatch.setattr(D, "new_since", lambda start: "BH FS 1")
    (tmp_path / "data" / "ir_web").mkdir(parents=True)
    (tmp_path / "data" / "ir_web" / "sites.json").write_text(json.dumps({"TASCO": ["u"], "HTC": ["u"]}))
    return tmp_path


def test_step_plan(env):
    s = D.steps(common.queue(), "SCHEDULED")
    names = [n for n, _, _ in s]
    assert names == ["fetch_sync", "set_news", "fetch_thaivi", "fetch_broker", "fetch_ir_web TASCO (dry run)", "rebuild_index"]
    assert s[0][2][0] == "BH,TASCO" and "--nlm" in s[0][2] and "off" in s[0][2]
    ir = s[4][2]
    assert "--apply" not in ir and ir[0] == "TASCO"                  # owner applies IR rows himself
    assert all("--actor" in a for n, _, a in s if n != "rebuild_index")
    assert s[3][2][:2] == ["--step", "email"] and "--no-gmail" in s[3][2]     # Outlook email moved here from the 12:30 task


def test_failed_step_does_not_stop_the_run(env):
    calls = []

    def runner(script, *args):
        calls.append(script)
        if script == "set_news.py":
            return "FAILED", 1
        if script == "fetch_thaivi.py":
            raise RuntimeError("boom")
        return "OK", 0
    res = D.run(actor="SCHEDULED", runner=runner, notify=False)
    assert calls[-1] == "rebuild_index.py" and len(calls) == 6
    assert res["status"].startswith("PARTIAL") and "set_news" in res["status"] and "fetch_thaivi" in res["status"]
    last = json.loads(D.LAST.read_text(encoding="utf-8"))
    assert last["new"] == "BH FS 1" and len(last["steps"]) == 6
    assert not D.LOCK.exists()
    rec = json.loads(common.AUDIT.read_text(encoding="utf-8").splitlines()[-1])
    assert rec["action"] == "DAILY_RUN" and rec["actor"] == "SCHEDULED" and rec["files"] == 1


def test_one_run_at_a_time(env):
    D.RUN_DIR.mkdir(parents=True, exist_ok=True)
    D.LOCK.write_text(f"{os.getpid()} now")                          # this process is alive -> busy
    assert D.run(runner=lambda *a: ("OK", 0), notify=False) is None
    D.LOCK.write_text("999999 old")                                   # dead pid -> stale lock is taken over
    assert D.run(runner=lambda *a: ("OK", 0), notify=False)["status"] == "OK"
