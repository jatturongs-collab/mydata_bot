> **Superseded 2026-11-21**: Quick update was replaced by fetch_sync (see `fetch_sync_MANUAL.md`). Kept for the CLI only.

# update_stock - one-click update of a stock the lake already has

## Dashboard
The left sidebar on every page has a **Quick update** box.
1. Pick a stock. The list only contains stocks that have a folder in `D:\data_lake\TH\`.
2. Click **Update <T>**. The run happens in the background, so you can keep using other pages.
3. While it runs, the box shows each step: 🔄 running · ✅ ok · ❌ failed · ⏳ busy · ➖ skipped. It refreshes every 5 s.
4. **Stop** ends the run after the current step finishes.
5. When the run is done, **Open readiness** opens Readiness › One stock for that ticker.

**Update settings** (in the expander below the box) holds one global preference that every click uses. It is saved in `data\update_prefs.json`, and a `.bak` copy of the previous version is kept.

| Setting | Default | Runs |
|---|---|---|
| fetch_set quick | on, 90 days | `fetch_set T --quick --quick-days N --nlm off` |
| SET news | off | `set_news --symbol T` (only news newer than the last run) |
| ThaiVI | off | `fetch_thaivi T` (only new posts) |
| Broker consensus / pack | off | `fetch_broker --step consensus pack export --ticker T` |
| NotebookLM | ask | off: skipped · ask: `nlm_update T` dry run · auto: `nlm_update T --apply` |

These steps always run afterwards: `rebuild_index T`, then the NotebookLM step, then `readiness T`.

Note: `--quick` skips MD&A, FS2, FS3 and One Report. To get a new quarter's MD&A, run Fetch › fetch_set in Quarter mode.

## CLI
    python -X utf8 scripts\update_stock.py BH
    python -X utf8 scripts\update_stock.py --stop
    python -X utf8 scripts\update_stock.py --show-prefs

## Rules
- A ticker on the blacklist, or a ticker with no lake folder, is refused. Use Fetch › new stock for a stock the lake does not have yet.
- Only one run at a time (`data\update_stock\run.lock`).
- If a step's script is already running elsewhere, that step is marked BUSY and the run continues.
- A failed step does not stop the next ones.
- Logs go to `logs\update_stock_runs\`. Each run adds one `update_stock` line to `logs\activity_audit.jsonl`.
- The lake is copy-only: a run adds new files and never replaces existing ones.
