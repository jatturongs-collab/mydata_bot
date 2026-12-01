#!/usr/bin/env python3
"""check_legacy_paths.py - find code that still points at retired paths (owner 1 Dec 2569).

Retired: C:\\ai\\, C:/ai/, /mnt/c/ai/, /home/jattu/  (old Windows / WSL layout, often left by AGY-written code).
Read-only: prints file:line:text for every hit and exits 1 if any are found, so the owner decides before anyone
"fixes" or uses them. Skips D:\\.AI\\mystock_os (never touched), .git, worktrees, caches. Comment / docstring lines
that only say "ported from ..." are listed separately as INFO (not a failure).

    python -X utf8 scripts\\check_legacy_paths.py               # scan D:\\.AI
    python -X utf8 scripts\\check_legacy_paths.py D:\\.AI\\my_project\\dashboard
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import audit  # noqa: E402

RETIRED = re.compile(r"(?i)(?<![\w.])(c:[\\/]+ai[\\/]|/mnt/c/ai\b|/home/jattu\b)")
PORTED = re.compile(r"(?i)\b(ported|replaces|from)\b")
# Only what an agent or a scheduled job would EXECUTE or FOLLOW: code, configs, skill instructions.
# Old reports / logs / work notes are history, not instructions, so they are skipped.
SKIP_DIRS = {".git", "__pycache__", "node_modules", "worktrees", "mystock_os", "_session_exports", ".venv", "venv",
             "work", "reports", "report", "logs", "doc", "data"}
EXTS = {".py", ".ps1", ".bat", ".cmd", ".sh", ".toml", ".yaml", ".yml", ".ini", ".cfg"}
SKILL_MD = re.compile(r"(?i)(SKILL.*\.md|workflow_.*\.md|GEMINI\.md|memory\.md)$")
SELF = Path(__file__).resolve()


def scan(root: Path):
    hits, info = [], []
    for p in root.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts) or not p.is_file() or not (
                p.suffix.lower() in EXTS or SKILL_MD.search(p.name) or p.name == "config.json"):
            continue
        if p.resolve() == SELF or p.name in {"AGENTS.md", "CLAUDE.md"}:
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if RETIRED.search(line):
                (info if PORTED.search(line) and p.suffix == ".py" else hits).append(f"{p}:{i}: {line.strip()[:160]}")
    return hits, info


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
    hits, info = scan(root)
    for h in hits:
        print("RETIRED-PATH", h)
    for h in info:
        print("INFO (ported-from note)", h)
    print(f"\n{len(hits)} retired-path line(s) need the owner's decision; {len(info)} ported-from note(s). Root: {root}")
    audit(str(root), "check_legacy_paths (read-only scan)", files=len(hits), status="SUCCESS" if not hits else "FOUND")
    sys.exit(1 if hits else 0)


if __name__ == "__main__":
    main()
