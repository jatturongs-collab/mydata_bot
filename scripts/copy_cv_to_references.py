r"""copy_cv_to_references.py - one-off (owner decision 2026-11-20): company-visit (CV) files now live in
references\cv\ and are no longer packed for NotebookLM. Copy what sits in transcripts\cv\ to references\cv\.

    python -X utf8 scripts\copy_cv_to_references.py           # dry run: what would be copied
    python -X utf8 scripts\copy_cv_to_references.py --apply   # copy (create-only, hash verified), then rebuild the index

The originals in transcripts\cv\ are left where they are (the lake never moves or deletes).
"""
import argparse, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry                                   # noqa: E402
from common import LAKE                           # noqa: E402
from receipt import Receipt                       # noqa: E402


def plan(market="TH"):
    """[(src, dest)] for every file in <T>\\transcripts\\cv\\ whose copy is not in <T>\\references\\cv\\ yet."""
    out = []
    for src_dir in sorted((LAKE / market).glob("*/transcripts/cv")):
        dest_dir = src_dir.parents[1] / "references" / "cv"
        for f in sorted(p for p in src_dir.iterdir() if p.is_file()):
            if not (dest_dir / f.name).exists():
                out.append((f, dest_dir / f.name))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args(argv)
    todo = plan()
    print(f"== copy_cv_to_references | {'APPLY' if a.apply else 'DRY RUN'} | {len(todo)} file(s)")
    for src, dest in todo:
        print(f"  {src.relative_to(LAKE)}  ->  {dest.relative_to(LAKE)}")
    if not a.apply or not todo:
        return 0
    touched = set()
    with Receipt("copy_cv_to_references", target=",".join(sorted({s.parents[2].name for s, _ in todo})), actor=a.actor) as r:
        for src, dest in todo:
            r.fetched()
            dest.parent.mkdir(parents=True, exist_ok=True)
            with src.open("rb") as h, open(dest, "xb") as out:      # create-only
                shutil.copyfileobj(h, out)
            shutil.copystat(src, dest)
            if r.verify_file(dest) and r.verify_true(registry.sha256_of(dest) == registry.sha256_of(src),
                                                     f"hash differs {dest.name}"):
                r.new()
                touched.add(src.parents[2].name)
    import rebuild_index
    rebuild_index.build(sorted(touched), quiet=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
