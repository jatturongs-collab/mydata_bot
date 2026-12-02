# mydata_bot - fetch zone rules

Inherits root rules: `D:\.AI\AGENTS.md`.

- May write ONLY: `D:\data_lake\<MKT>\<TICKER>\{filings,transcripts,references,_nlm_staged}` and `D:\data_lake\etc\sectors\<Sector>\` (sector / industry papers, English folder names) (create / append, never overwrite or delete; derived index files `MANIFEST.md`, `manifest.json`, `broker_research.md`, `*.card.md` may be rewritten) and `D:\.AI\mydata_bot\logs\` and `D:\.AI\mydata_bot\data\` (SQLite caches, staging, backup).
- Tisco exception (owner approved 2026-11-21, for now): `fetch_broker --step tisco` may also write the Tisco inbox `D:\data_lake\etc\tisco_broker\` and the archive `G:\My Drive\data_lake\etc\tisco_broker\` (both from `config\config.json`). An inbox PDF may be MOVED to the archive (copy, sha256 check, then remove the inbox copy) to save local disk; nothing in the archive or the lake is deleted. Every Tisco download is recorded in `data\tisco.db`, so a paper is never downloaded twice.
- Backup exception (owner approved 2026-11-21): `scripts\backup_lake.py` may copy `D:\data_lake` into `G:\My Drive\data_lake` (`backup_dir` in `config\config.json`): add new files and update changed ones, never replace a newer copy on G:, never delete anything on D: or G: (no `/PURGE`, no `/MIR`). The Tisco inbox is skipped (`fetch_broker --step tisco` files it). Trimming D: to hold/watch stocks is NOT approved yet.
- Portfolio exception (owner approved 2026-11-22): the dashboard page `Portfolio` is plugged in from `D:\.AI\my_project\portfolio-manager\dashboard\page_portfolio.py` (one `st.Page` line in `dashboard\streamlit_app.py`). Its Refresh button runs `portfolio-manager\scripts\build_portfolio.py`, which may write ONLY `D:\.AI\my_project\portfolio-manager\data\report\` (rewrites its own outputs each run; reads `data\input\`, `data\reference\` and the SET factsheets in `G:\My Drive\00_AI_Project\Thstock` read-only). One refresh at a time (lock file `data\report\.refresh.lock`); each refresh appends one line to `logs\activity_audit.jsonl`. The portfolio code and its rules live in portfolio-manager, not here.
- Remove-stock exception (owner approved 2026-12-02): `scripts\remove_stock.py <T> --apply` (or Lists page -> Remove a stock) may MOVE `<lake>\<MKT>\<T>\`, `data\staging\<T>\` and `data\ir_web\<T>\` into `D:\data_lake\etc\_removed\<T>_<stamp>\`, save then clear that stock's registry rows, and drop its lines from holdlist / watchlist (.bak kept). Nothing is deleted; NotebookLM is not touched. Never delete a lake folder by hand: stale registry rows block the re-fetch (TRT 2026-12-02).
- Never touch `D:\.AI\mystock_os\`.
- Secrets only in `.env` in this folder; never print or log values. Do not create `.env` for the owner.
- No ANTHROPIC_API_KEY or paid services without asking.
- Fetch politely: delays, honest User-Agent, no bot evasion.
- Routing: FS/MDA/One-Report/factsheet -> `filings\`; Oppday -> `transcripts\`; broker/news/ThaiVI -> `references\` (broker PDFs as real copies, by `fetch_broker.py`); sector papers -> `D:\data_lake\etc\sectors\<Sector>\`.
- Outside data series (owner 1 Dec 2569): used by >= 2 stocks -> `etc\sectors\<Sector>\`; used by 1 stock -> `<TICKER>\references\leading\`; unsure -> ask the owner. When a second stock needs it, move it to the sector folder (no duplicate copies).
- Ticker folders: `filings\` (Tier 1), `transcripts\` (Tier 3 management), `references\` (opinion), `references\leading\` (Tier 3 outside data series, TYPE `LEADING`, e.g. `2026-10-31_LEADING_customs-hs84717020.csv` by `fetch_thai_customs.py --series htech`; never packed for NotebookLM), `_nlm_staged\`.
- All file names come from one function `make_name()` in `scripts\naming.py`.
- Every action appends one line to `logs\activity_audit.jsonl` (timestamp, actor, host, target, action, files, status).
- Paths come only from `config\config.json` (pathlib). Run python with `-X utf8`.
- Queue order (PENDING-3): blacklist skip -> holdlist -> watchlist.

## Retired paths - stop and ask (owner 1 Dec 2569)
- Applies to every agent (Claude, AGY/Antigravity, Codex, Gemini). `C:\ai\`, `C:/ai/`, `/mnt/c/ai/`, `/home/jattu/` are retired. Before reading, writing, or putting into code any of these paths: STOP, tell the owner the file + line + path and what you meant to do, and wait for the owner's yes. Never fall back to them silently.
- Use `D:\data_lake\` instead (factsheets: `D:\data_lake\TH\<TICKER>\references\<date>_FACTSHEET_*`); paths from `D:\.AI\mydata_bot\config\config.json`. Scan: `python -X utf8 D:\.AI\mydata_bot\scripts\check_legacy_paths.py`.
