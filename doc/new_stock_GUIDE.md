# New stock / Update stock - short guide

Replaces the TRT notes of 2 Dec 2026 (FETCH_WORKFLOW_GUIDE, NEW_STOCK_STEPS, QUICK_REFERENCE, FAQ,
IMPROVEMENTS_SUMMARY), which blamed the TRT problem on the wrong cause. Those are kept, unchanged, in
`_session_exports\old_notes\` (not in git).

## Which mode

Dashboard: **Fetch -> New stock / Update stock**. Command line: `scripts\new_stock.py`.

| Situation | Mode | Command line |
|---|---|---|
| The lake has no folder for the stock yet | **New stock** | `python -X utf8 scripts\new_stock.py TRT --mode new --list watchlist --nlm ask` |
| The stock exists, you want new data | **Update stock** | `python -X utf8 scripts\new_stock.py TRT --mode update --nlm ask` |
| One quarter only | Fetch -> fetch_update | `python -X utf8 scripts\fetch_update.py TRT --period 2569Q3` |

`--nlm`: `off` = never upload, `ask` = readiness shows 🔵 and you press **Update NotebookLM**, `auto` = upload at the end.

## What one run does

1. `fetch_set` downloads into `data\staging\<T>\`, then copies the new files into `D:\data_lake\TH\<T>\`
   (`filings\`, `transcripts\`, `references\`), names from `make_name()`, each copy checked by SHA-256.
   Copy-only: it never overwrites or deletes in the lake. `--no-lake` skips the copy, `--lake-dry-run` only lists it.
2. ThaiVI, broker papers, index (INDEX.csv / MANIFEST.md), NotebookLM (per `--nlm`), readiness.
3. The console line `data_lake naming (copy): T  items=N new=M` says how many files were copied.
   `new` far below `items` on a fresh stock means something is wrong: see below.

## Check the result

Dashboard **Readiness** (or `python -X utf8 scripts\readiness.py TRT`): 🟢 ready · 🟡 behind / a choice waits for you ·
🔵 waiting for your Update NotebookLM (not an error) · 🔴 problem · ⚪ not applicable.
Looking in the lake folder itself is fine too; Readiness just summarises it.

## What really went wrong with TRT (2 Dec 2026)

The TRT lake folder was deleted by hand for a fresh start. The bot's registry (`data\registry.db`) still remembered
every file, so the next New stock run skipped 133 filings and 22 AGM papers as "already in the lake" and copied 4.
Fixed: a registry row now counts only while its file exists (`registry.find_live`). Two more gaps fixed the same day:
factsheets from staging never reached the lake, and FS2 took only 2 quarters when SEC iDisc answered 403.

**Never delete a lake folder by hand.** Use **Lists -> Remove a stock** (or `scripts\remove_stock.py T --apply`):
it moves the folders to `D:\data_lake\etc\_removed\<T>_<time>\` and clears the registry rows, so a re-fetch works.

## Known data quirks

- TRT FY-2568: SET's annual FS zip has the auditor's report saved as `NOTES.DOCX`. Use
  `2025-12-31_FS_FY-2568_notes_from-one-report.txt` (One Report 2568 pages 229-287).
- Stocks whose fiscal year does not end in December: set `fy_end_month` and `set_quarter_label` (start / end)
  in `config\fiscal_year_end.csv`. Check one SET FS2 folder name against its statement header to pick.

## Stuck run

`python -X utf8 scripts\new_stock.py --stop` (or `fetch_set.py --stop`) stops after the current step.
