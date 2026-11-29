"""Phase 3: email parsing (ported) and the email step with a fake Gmail and a fake Outlook.
The rule under test: an email is trashed / deleted only when every paper for a known stock is safe in the lake."""
from email.message import EmailMessage
from pathlib import Path

import broker_email as E
import fetch_broker as F

TXT = "Hospital earnings preview. International patients rose 18% YoY in 3Q26. " * 12
KNOWN = {"PR9", "BCH", "BH", "NSL"}


# ------------------------------------------------------------- parsing (ported from fetch_paper tests)
def test_extract_bls_items():
    subject = "Research : 2 รายงานใหม่ - PR9 - ผู้ป่วยไทยคาดหนุนกำไรไตรมาส 3/69 ทำสถิติสูงสุดใหม่"
    html = """<td>PR9 - ผู้ป่วยไทยคาดหนุนกำไรไตรมาส 3/69</td><a href="https://tr.bualuang.co.th/pur/abc123">อ่านฉบับเต็ม</a>
              <td>BCH - คาดกำไรฟื้นตัว</td><a href="https://tr.bualuang.co.th/pur/def456">อ่านฉบับเต็ม</a>"""
    assert E.extract_bls_items(subject, html, KNOWN) == [("PR9", "https://tr.bualuang.co.th/pur/abc123"),
                                                         ("BCH", "https://tr.bualuang.co.th/pur/def456")]


def test_extract_yuanta_items_skips_technical_section():
    html = """<p>บทวิเคราะห์หุ้นรายตัว</p><p>- NSL - แนวโน้มกำไร <a href="https://cms.yuanta.co.th/emt/20261007_NSL.pdf">คลิก</a></p>
              <p>บทวิเคราะห์ทางเทคนิค</p><p>- PTT - แนวรับ <a href="https://cms.yuanta.co.th/emt/tech.pdf">คลิก</a></p>"""
    assert E.extract_yuanta_items(html, {"NSL", "PTT"}) == [("NSL", "https://cms.yuanta.co.th/emt/20261007_NSL.pdf")]


def test_ks_ticker_rules():
    assert E.ks_ticker("KS: PR9 (Outperform) - กำไรดี", KNOWN) == "PR9"
    assert E.ks_ticker("KS: (แก้ไข BCH) Earnings review", KNOWN) == "BCH"
    assert E.ks_ticker("KS: Healthcare Sector - weekly", KNOWN) == "__HEALTHCARE_SECTOR__"
    assert E.ks_ticker("KS: Strategy - BH and PR9", KNOWN) is None
    assert E.ks_ticker("KS: XYZ update", KNOWN) is None and E.ks_ticker("Re: PR9", KNOWN) is None


def test_known_tickers_are_queue_plus_lake_folders(lake, monkeypatch):
    (lake / "TH" / "OSP").mkdir(parents=True)
    (lake / "TH" / "_migration").mkdir()
    monkeypatch.setattr(E, "LAKE", lake)
    monkeypatch.setattr(E, "queue", lambda: ["BH", "CPALL"])
    assert E.known_tickers() == {"BH", "CPALL", "OSP"}


# ------------------------------------------------------------- fake Gmail
class FakeIMAP:
    boxes = {}

    def __init__(self, host):
        self.trashed, self.expunged = [], False

    def login(self, u, p):
        if p != "app-pw":
            raise Exception("AUTHENTICATIONFAILED")

    def select(self, box, readonly=False):
        self.readonly = readonly

    def search(self, charset, crit):
        ids = [k for k, (frm, _, _) in self.boxes.items() if frm.split("@")[-1].split(">")[0] in crit]
        return "OK", [b" ".join(ids)]

    def fetch(self, ids, what):
        if "HEADER" in what:
            return "OK", [(k + b" (BODY[HEADER]", self._msg(k).as_bytes()) for k in ids.split(b",")]
        return "OK", [(ids + b" (BODY[]", self._msg(ids).as_bytes())]

    def _msg(self, k):
        frm, subj, html = self.boxes[k]
        m = EmailMessage()
        m["From"], m["Subject"], m["Date"] = frm, subj, "Thu, 12 Nov 2026 08:00:00 +0700"
        m.set_content(html, subtype="html")
        return m

    def store(self, mid, op, flag):
        assert not self.readonly, "store on a read-only mailbox"
        if "Trash" in flag:
            self.trashed.append(mid)

    def expunge(self):
        self.expunged = True

    def logout(self):
        pass


def _gmail(monkeypatch, tmp_path, make_pdf, boxes, fail_urls=()):
    import imaplib
    FakeIMAP.boxes = boxes
    made = {}
    monkeypatch.setattr(imaplib, "IMAP4_SSL", lambda host: made.setdefault("m", FakeIMAP(host)))
    monkeypatch.setattr(E, "gmail_credentials", lambda: ("me@example.com", "app-pw"))
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")

    def dl(url, dest_dir, prefix):
        if url in fail_urls:
            return None, "HTTP 500, not a PDF"
        return make_pdf(dest_dir / (prefix + url.rsplit("/", 1)[-1] + ".pdf"), [TXT + url]), ""
    monkeypatch.setattr(E, "download_email_pdf", dl)
    return made


BLS = "research@service.bualuang.co.th"


def test_gmail_publishes_and_trashes_only_safe_emails(lake, conn, make_pdf, tmp_path, monkeypatch):
    boxes = {
        b"1": (BLS, "Research : 1 รายงานใหม่ - PR9 - ok", 'PR9 - x <a href="https://tr.b/ok1">อ่านฉบับเต็ม</a>'),
        b"2": (BLS, "Research : 1 รายงานใหม่ - BCH - fails", 'BCH - y <a href="https://tr.b/bad">อ่านฉบับเต็ม</a>'),
        b"3": (BLS, "Research : 1 รายงานใหม่ - ZZZ - not ours", 'ZZZ - z <a href="https://tr.b/zzz">อ่านฉบับเต็ม</a>'),
    }
    made = _gmail(monkeypatch, tmp_path, make_pdf, boxes, fail_urls={"https://tr.b/bad"})
    F.email_gmail(conn, KNOWN)
    m = made["m"]
    assert m.trashed == [b"1"] and m.expunged                         # 2 failed, 3 is for a stock we do not follow
    assert [p.name for p in (lake / "TH" / "PR9" / "references").glob("*.pdf")] == ["2026-11-12_BROKER_BLS_ok1.pdf"]
    assert not (lake / "TH" / "BCH").exists()
    assert not list((tmp_path / "staging").rglob("*.pdf"))


def test_gmail_dry_run_and_no_delete_never_trash(lake, conn, make_pdf, tmp_path, monkeypatch):
    boxes = {b"1": (BLS, "Research : 1 รายงานใหม่ - PR9 - ok", 'PR9 - x <a href="https://tr.b/ok1">อ่านฉบับเต็ม</a>')}
    made = _gmail(monkeypatch, tmp_path, make_pdf, boxes)
    F.email_gmail(conn, KNOWN, dry=True)
    assert made["m"].trashed == [] and not (lake / "TH").exists()
    made.clear()
    F.email_gmail(conn, KNOWN, no_delete=True)
    assert made["m"].trashed == [] and list((lake / "TH" / "PR9" / "references").glob("*.pdf"))


def test_gmail_without_credentials_is_a_reported_failure(lake, conn, monkeypatch, capsys):
    monkeypatch.setattr(E, "gmail_credentials", lambda: ("", ""))
    F.email_gmail(conn, KNOWN)
    out = capsys.readouterr().out
    assert "[ERROR] fetch_broker email gmail" in out and "missing in mydata_bot/.env" in out


def test_gmail_wrong_password_never_echoes_secrets(lake, conn, make_pdf, tmp_path, monkeypatch, capsys):
    _gmail(monkeypatch, tmp_path, make_pdf, {})
    monkeypatch.setattr(E, "gmail_credentials", lambda: ("me@example.com", "wrong-secret"))
    F.email_gmail(conn, KNOWN)
    out = capsys.readouterr().out
    assert "login refused" in out and "wrong-secret" not in out and "me@example.com" not in out


# ------------------------------------------------------------- fake Outlook
def test_outlook_saves_publishes_and_deletes_only_safe(lake, conn, make_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(F, "STAGING", tmp_path / "staging")
    rows = [{"entry_id": "A", "subject": "KS: BH (Neutral) - 3Q results", "received": "2026-11-12", "pdfs": ["BH.pdf"]},
            {"entry_id": "B", "subject": "KS: Healthcare Sector - weekly", "received": "2026-11-10", "pdfs": ["HC.pdf"]},
            {"entry_id": "C", "subject": "KS: Strategy - market", "received": "2026-11-10", "pdfs": ["S.pdf"]},
            {"entry_id": "D", "subject": "KS: PR9 (Outperform)", "received": "2026-11-09", "pdfs": ["PR9.pdf"]}]
    calls = []

    def run_ks(mode, **kw):
        calls.append(mode)
        if mode == "list":
            return rows
        if mode == "save":
            ids = Path(kw["Ids"]).read_text(encoding="utf-8").split()
            out = []
            for i, eid in enumerate(ids, 1):
                if eid == "D":
                    out.append({"entry_id": "D", "ok": False, "error": "locked"})
                    continue
                p = make_pdf(Path(kw["OutDir"]) / str(i) / f"{eid}.pdf", [TXT + eid])
                out.append({"entry_id": eid, "ok": True, "files": [str(p)]})
            return out
        deleted = Path(kw["Ids"]).read_text(encoding="utf-8").split()
        calls.append(sorted(deleted))
        return [{"entry_id": d, "ok": True} for d in deleted]
    monkeypatch.setattr(E, "run_ks", run_ks)
    F.email_outlook(conn, KNOWN)
    assert calls == ["list", "save", "delete", ["A", "B"]]                 # C not ours, D failed: both kept
    assert list((lake / "TH" / "BH" / "references").glob("*_BROKER_KS_*.pdf"))
    assert list((lake / "etc" / "sectors" / "Hospital").glob("*_BROKER_KS_*.pdf"))
    assert not list((tmp_path / "staging").rglob("*.pdf"))
