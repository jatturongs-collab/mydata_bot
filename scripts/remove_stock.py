r"""remove_stock.py - take one stock out of the bot completely, without losing anything (owner approved 2026-12-02).

    python -X utf8 scripts\remove_stock.py TRT              # dry run: list what would move / change
    python -X utf8 scripts\remove_stock.py TRT --apply      # do it

Why: deleting a lake folder by hand leaves the registry rows, staging and list entries behind (TRT 2026-12-02:
the stale rows then blocked the re-fetch). This does every part in one go, and MOVES instead of deleting:

  1. lake folder   <lake>\<MKT>\<T>\           -> <lake>\etc\_removed\<T>_<stamp>\lake\
  2. staging       data\staging\<T>\            -> <lake>\etc\_removed\<T>_<stamp>\staging\
  3. IR web cache  data\ir_web\<T>\             -> <lake>\etc\_removed\<T>_<stamp>\ir_web\   (saved IR URLs kept)
  4. registry      rows of <T> (items + watermarks) saved to registry_rows.json there, then removed from registry.db
  5. lists         <T> lines taken out of holdlist.txt / watchlist.txt (a .bak copy is kept, as the Lists page does)
  NOT touched: the NotebookLM notebook (delete it yourself in NotebookLM), the blacklist, other stocks.

To undo: move the folders back and re-add the ticker to a list; the next fetch re-registers the files.
One line in logs\activity_audit.jsonl per run.
"""
import argparse, json, shutil, sqlite3, sys
from datetime import datetime
from pathlib import Path

import common
import registry

LISTS = ("holdlist", "watchlist")


def archive_dir(T, stamp):
    return common.ETC / "_removed" / f"{T}_{stamp}"


def _registry_rows(T):
    if not registry.DB.is_file():
        return [], []
    c = registry._c()
    items = c.execute("SELECT source_key, sha256, path, kind, ticker, first_seen FROM items "
                      "WHERE ticker=? OR source_key LIKE ?", (T, f"%|{T}")).fetchall()
    marks = c.execute("SELECT source, ticker, last_value, updated FROM watermarks WHERE ticker=?", (T,)).fetchall()
    return items, marks


def _list_hits(T):
    out = {}
    for name in LISTS:
        f = common.ROOT / "config" / f"{name}.txt"
        if f.is_file():
            n = sum(1 for l in f.read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip().upper() == T)
            if n:
                out[name] = n
    return out


def plan(T, market="TH"):
    """What remove would do -> dict (nothing changed)."""
    T = T.upper()
    folders = [("lake", common.ticker_dir(T, market)), ("staging", common.DATA_DIR / "staging" / T),
               ("ir_web", common.DATA_DIR / "ir_web" / T)]
    found = [(k, p, sum(1 for f in p.rglob("*") if f.is_file())) for k, p in folders if p.is_dir()]
    items, marks = _registry_rows(T)
    return {"ticker": T, "folders": found, "registry_items": len(items), "watermarks": len(marks),
            "lists": _list_hits(T)}


def show(p):
    T = p["ticker"]
    print(f"== remove_stock {T}")
    for k, path, n in p["folders"]:
        print(f"  move   {k:<8} {path}  ({n} files)")
    print(f"  clear  registry  {p['registry_items']} item rows, {p['watermarks']} watermarks (saved to registry_rows.json)")
    for name, n in p["lists"].items():
        print(f"  remove {name}.txt  {n} line(s)")
    print("  keep   NotebookLM notebook (delete it yourself), blacklist, saved IR URLs")
    if not p["folders"] and not p["registry_items"] and not p["watermarks"] and not p["lists"]:
        print("  nothing to remove")


def apply(T, market="TH", actor="CLI_MANUAL"):
    """Do it. Returns the archive folder (or None when there was nothing)."""
    T = T.upper()
    p = plan(T, market)
    if not p["folders"] and not p["registry_items"] and not p["watermarks"] and not p["lists"]:
        return None
    dest = archive_dir(T, datetime.now().strftime("%Y%m%d_%H%M%S"))
    dest.mkdir(parents=True, exist_ok=False)
    moved = 0
    for k, path, n in p["folders"]:
        shutil.move(str(path), str(dest / k))
        moved += n
    items, marks = _registry_rows(T)
    (dest / "registry_rows.json").write_text(json.dumps(
        {"items": [dict(zip(("source_key", "sha256", "path", "kind", "ticker", "first_seen"), r)) for r in items],
         "watermarks": [dict(zip(("source", "ticker", "last_value", "updated"), r)) for r in marks]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    if items or marks:
        c = registry._c()
        c.execute("DELETE FROM items WHERE ticker=? OR source_key LIKE ?", (T, f"%|{T}"))
        c.execute("DELETE FROM watermarks WHERE ticker=?", (T,))
        c.commit()
    for name in p["lists"]:
        f = common.ROOT / "config" / f"{name}.txt"
        shutil.copy2(f, f.with_suffix(".bak"))
        keep = [l for l in f.read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip().upper() != T]
        f.write_text("\n".join(keep).rstrip() + "\n", encoding="utf-8")
    (dest / "README.txt").write_text(
        f"{T} removed {datetime.now():%Y-%m-%d %H:%M} by {actor}.\nlake\\ staging\\ ir_web\\ = the moved folders; "
        f"registry_rows.json = the registry rows that were cleared; lists: {p['lists'] or 'none'}.\n"
        f"Undo: move lake\\ back to {common.ticker_dir(T, market)} and re-add {T} to a list.\n", encoding="utf-8")
    common.audit(T, "remove_stock", files=moved, status=f"SUCCESS archived {dest}", actor=actor)
    return dest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticker")
    ap.add_argument("--market", default="TH")
    ap.add_argument("--apply", action="store_true", help="do it (default: dry run)")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args(argv)
    p = plan(a.ticker, a.market)
    show(p)
    if not a.apply:
        print("dry run only - re-run with --apply")
        return 0
    dest = apply(a.ticker, a.market, a.actor)
    print(f"[done] archived to {dest}" if dest else "[done] nothing to remove")
    return 0


if __name__ == "__main__":
    sys.exit(main())
