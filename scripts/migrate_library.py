"""Phase 2: copy the old library C:/ทุกบริษัท/<T> into D:/data_lake/TH/<T> (+ _analysis to mystock_os).

Default = DRY RUN (writes nothing). --apply copies.
Never moves, deletes or overwrites. Names are kept exactly as they are.
Run:  python -X utf8 migrate_library.py CPALL [CPAXT ...] [--apply]
"""
import argparse, csv, hashlib, json, re, shutil, socket, sys, zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

CFG = Path(__file__).resolve().parents[1] / "config" / "config.json"
cfg = json.loads(CFG.read_text(encoding="utf-8"))
LAKE = Path(cfg["data_lake_dir"])
OS_DIR = Path(cfg["mystock_dir"])
LIB = Path(cfg.get("legacy_library_dir", "C:/ทุกบริษัท"))
LOG = Path(cfg["mydata_dir"]) / "logs" / "activity_audit.jsonl"
MIG = LAKE / "etc" / "_migration"   # moved under etc\ 2026-11-21 (common.MIGRATION_DIR)

OFFICIAL = re.compile(r"^\d{4}-\d{2}-\d{2}_(FS|MDA|One-Report|56-1|AGM|PR)_")
OPPDAY = re.compile(r"^\d{4}-\d{2}-\d{2}_Oppday_")
TWINNABLE = {".pdf", ".docx", ".xlsx"}          # twin can be generated with stdlib/installed libs
LEGACY = {".doc", ".xls"}                       # no converter installed -> report only


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def plan_ticker(t: str):
    """Return (rows, needs). row = (src, dst, action, note)."""
    src_root = LIB / t
    dst_root = LAKE / "TH" / t
    papers = OS_DIR / "papers" / t
    rows, needs = [], []
    if not src_root.is_dir():
        return rows, [(str(src_root), "ticker folder not found", "skip")]
    for p in sorted(src_root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src_root)
        top = rel.parts[0]
        if top == "_analysis":
            dst = papers / rel
        elif top == "_reference":
            dst = dst_root / "references" / Path(*rel.parts[1:])
        elif len(rel.parts) == 1:
            if OFFICIAL.match(p.name):
                dst = dst_root / "filings" / p.name
            elif OPPDAY.match(p.name):
                dst = dst_root / "transcripts" / p.name
            else:
                needs.append((str(p), "top-layer file fits no naming pattern",
                              "suggest: filings\\ if it is a copy of an official document, else references\\"))
                continue
        else:
            needs.append((str(p), "unknown sub-folder", "ask"))
            continue
        rows.append((p, dst, "SKIP_EXISTS" if dst.exists() else "COPY", ""))
    # twins for filings/transcripts originals
    names = {r[1].name for r in rows}
    for p, dst, act, _ in list(rows):
        if dst.parent.name not in ("filings", "transcripts"):
            continue
        ext = p.suffix.lower()
        twin = dst.with_suffix(".txt")
        if ext in TWINNABLE | LEGACY and twin.name not in names and not twin.exists():
            if ext in TWINNABLE:
                rows.append((p, twin, "TWIN_GEN", ext))
            else:
                rows.append((p, twin, "NO_TWIN", f"legacy {ext}: no converter installed"))
    return rows, needs


def make_twin(src: Path, dst: Path) -> None:
    ext = src.suffix.lower()
    if ext == ".pdf":
        import pdfplumber
        with pdfplumber.open(src) as pdf:
            text = "\n".join(f"=== Page {i+1} ===\n{pg.extract_text() or ''}" for i, pg in enumerate(pdf.pages))
    elif ext == ".docx":
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        with zipfile.ZipFile(src) as z:
            root = ET.fromstring(z.read("word/document.xml"))
        paras = ["".join(t.text or "" for t in p.iter("{%s}t" % ns["w"])) for p in root.iter("{%s}p" % ns["w"])]
        text = f"# source: {src.name}\n" + "\n".join(paras)
    elif ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
        out = [f"# source: {src.name}"]
        for ws in wb.worksheets:
            if ws.title.startswith("DS_INTERNAL"):
                continue
            out.append(f"## sheet: {ws.title}")
            for row in ws.iter_rows(values_only=True):
                if any(c is not None for c in row):
                    out.append("\t".join("" if c is None else str(c) for c in row))
        text = "\n".join(out)
    else:
        raise ValueError(ext)
    dst.write_text(text, encoding="utf-8")


def audit(ticker, action, files, status):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    rec = {"timestamp": datetime.now().isoformat(timespec="seconds"), "actor": "CLI_MANUAL",
           "host": socket.gethostname(), "target": ticker, "action": action,
           "files": files, "status": status}
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    all_needs = []
    for t in a.tickers:
        rows, needs = plan_ticker(t)
        all_needs += [(t,) + n for n in needs]
        counts = {}
        for _, _, act, _ in rows:
            counts[act] = counts.get(act, 0) + 1
        print(f"\n=== {t} ({'APPLY' if a.apply else 'DRY RUN'}) {counts} needs_decision={len(needs)}")
        if not a.apply:
            for s, d, act, note in rows:
                zone = "papers/_analysis" if "papers" in d.parts else d.relative_to(LAKE / "TH" / t).parts[0]
                print(f"{act:11} {zone:15} {s.relative_to(LIB / t) if act != 'TWIN_GEN' or True else ''} {('-> ' + d.name) if act in ('TWIN_GEN','NO_TWIN') else ''} {note}")
            for n in needs:
                print(f"NEEDS       {n[0]}  | {n[1]}")
            continue
        MIG.mkdir(parents=True, exist_ok=True)
        mapping = MIG / "mapping.csv"
        new = not mapping.exists()
        done, bad = 0, 0
        with mapping.open("a", newline="", encoding="utf-8") as mf:
            w = csv.writer(mf)
            if new:
                w.writerow(["ticker", "old_path", "new_path", "action", "sha256_src", "sha256_dst", "status"])
            for s, d, act, note in rows:
                status, hs, hd = "ok", "", ""
                try:
                    if act == "COPY":
                        d.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(s, d)
                        hs, hd = sha(s), sha(d)
                        if hs != hd:
                            status = "HASH_MISMATCH"; bad += 1
                    elif act == "TWIN_GEN":
                        make_twin(s, d)
                    elif act in ("SKIP_EXISTS", "NO_TWIN"):
                        status = note or "skipped"
                except Exception as e:  # report, keep going
                    status = f"ERROR {e}"; bad += 1
                w.writerow([t, str(s), str(d), act, hs, hd, status])
                done += 1
        with (MIG / "needs_decision.csv").open("a", newline="", encoding="utf-8") as nf:
            w = csv.writer(nf)
            for n in needs:
                w.writerow([t, *n])
        # MANIFEST
        base = LAKE / "TH" / t
        lines = [f"# MANIFEST {t}", "", f"generated: {datetime.now():%Y-%m-%d %H:%M}", "",
                 "| folder | file | bytes |", "|---|---|---|"]
        for sub in ("filings", "transcripts", "references"):
            for f in sorted((base / sub).rglob("*")) if (base / sub).is_dir() else []:
                if f.is_file():
                    lines.append(f"| {sub} | {f.relative_to(base / sub)} | {f.stat().st_size} |")
        (base / "MANIFEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        audit(t, "MIGRATE_LIBRARY", done, "SUCCESS" if not bad else f"WARNING {bad} problems")
        print(f"applied {done} rows, problems={bad}")
    if not a.apply and all_needs:
        print("\n(needs_decision rows are written only with --apply)")


if __name__ == "__main__":
    main()
