"""Receipt: every job ends with ONE summary line so you know it worked.

    with Receipt("set_news", target="*") as r:
        r.fetched(3017); r.new(2776); r.duplicate(241)
        r.verify_file(path)            # checks the file really exists and is not empty
        r.fail("reason")               # counted; job becomes WARNING/ERROR

Writes: logs/receipts.jsonl + activity_audit.jsonl; prints the line;
sends a Telegram message ONLY when status is ERROR (and notify=True).
Success = no failures AND every verify_file()/verify_true() passed. 'Call returned' is not enough.
"""
import json, os
from datetime import datetime
from pathlib import Path
from common import LOG_DIR, audit, telegram

RECEIPTS = LOG_DIR / "receipts.jsonl"


class Receipt:
    def __init__(self, job, target="*", actor="CLI_MANUAL", notify=True):
        self.job, self.target, self.actor, self.notify = job, target, actor, notify
        self.n = {"fetched": 0, "new": 0, "duplicate": 0, "failed": 0, "verified": 0, "unverified": 0}
        self.errors = []
        self.t0 = datetime.now()

    # counters
    def fetched(self, k=1): self.n["fetched"] += k
    def new(self, k=1): self.n["new"] += k
    def duplicate(self, k=1): self.n["duplicate"] += k

    def fail(self, why):
        self.n["failed"] += 1
        self.errors.append(str(why)[:300])

    def verify_file(self, path):
        p = Path(path)
        ok = p.is_file() and p.stat().st_size > 0
        self.n["verified" if ok else "unverified"] += 1
        if not ok:
            self.errors.append(f"not on disk or empty: {p}")
        return ok

    def verify_true(self, ok, why):
        self.n["verified" if ok else "unverified"] += 1
        if not ok:
            self.errors.append(why)
        return ok

    @property
    def status(self):
        if self.n["unverified"] or (self.n["failed"] and not self.n["new"] and not self.n["duplicate"]):
            return "ERROR"
        if self.n["failed"]:
            return "WARNING"
        return "SUCCESS"

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if ev is not None:
            self.fail(f"{et.__name__}: {ev}")
            self.n["unverified"] += 1
        st = self.status
        secs = round((datetime.now() - self.t0).total_seconds(), 1)
        line = (f"[{st}] {self.job} {self.target}: fetched {self.n['fetched']} | new {self.n['new']} | "
                f"duplicate {self.n['duplicate']} | failed {self.n['failed']} | verified {self.n['verified']} | {secs}s")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with RECEIPTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"timestamp": datetime.now().isoformat(timespec="seconds"), "job": self.job,
                                "target": self.target, "status": st, **self.n, "seconds": secs,
                                "errors": self.errors}, ensure_ascii=False) + "\n")
        audit(self.target, self.job, self.n["new"], st if not self.errors else f"{st} {self.errors[0]}", self.actor)
        print(line)
        for e in self.errors[:3]:
            print("   !", e)
        if st == "ERROR" and self.notify and not os.environ.get("MYDATA_NO_NOTIFY"):  # env: testing only
            telegram(f"MyData {self.job} ERROR: {self.errors[0] if self.errors else 'see logs'}")
        return ev is not None and False  # never swallow exceptions
