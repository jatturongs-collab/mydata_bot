# Readiness, NotebookLM update, New stock — Manual

Three tools that answer "is this stock's data ready to use?", and fix what isn't.
Run Python with UTF-8: `python -X utf8 scripts\<script>.py ...`

## 1. readiness.py — the checks (no network)

```
python -X utf8 scripts\readiness.py VIH
python -X utf8 scripts\readiness.py VIH,CPALL --json
```

| Check | 🟢 when | Fix |
|---|---|---|
| lake | `D:\data_lake\TH\<T>` exists | new_stock |
| filings | newest FS **and** MD&A are the expected quarter: the latest quarter whose deadline has passed (quarter end + 45 days; Q4 / annual + 60 days). 🟡 one quarter behind, 🔴 older or none | `fetch_set --period` |
| oppday | newest Oppday transcript within one quarter of expected (⚪ none: not every company presents) | fetch_set |
| thaivi | last ThaiVI fetch ≤ 7 days (🟡 ≤ 30) | fetch_thaivi |
| broker | newest broker paper ≤ 90 days (⚪ none) | fetch_broker |
| index | every lake file is in `INDEX.csv`, nothing indexed is gone, and `MANIFEST.md` is newer than the newest file | rebuild_index |
| nlm_pack | `_nlm_staged\manifest.json` covers every filing / transcript the packer would take | nlm_update |
| nlm_book | notebook listed in `notebooks-index.md` and every staged source verified in it; if the last sync stopped for your decision, the reason (from `_nlm_staged\nlm_blocked.json`) | nlm_update |

Notes:
- A **re-dated copy** of a document already staged (e.g. the One Report saved again under its real publish date) is not
  counted as new: it is the same report, and a delta source could not take the same name anyway.
- Companies with a non-December fiscal year can show 🟡 on filings; read the detail text.
- The index is refreshed by the fetch scripts themselves: fetch_set after publishing, fetch_thaivi for stocks that got
  new lake files, fetch_broker for the stocks it ran (or wrote papers for) — each only where the index is out of date
  (`rebuild_index.refresh`). **Rebuild index** on the card, or `python -X utf8 scripts\rebuild_index.py <T>`, is
  there for anything else.

## 2. nlm_update.py — NotebookLM in one step

```
python -X utf8 scripts\nlm_update.py VIH            # dry run: what would be staged / uploaded
python -X utf8 scripts\nlm_update.py VIH --apply    # stage + upload + verify
```

- No staged pack yet → `nlm_packer --apply` (first pack). New lake files → `nlm_packer --delta --apply`
  (each new period becomes an extra source; existing sources are never changed).
- Then `nlm_sync --apply` for sources not yet verified in the notebook. `--allow-nonempty` is passed only for a
  notebook listed in `notebooks-index.md` (one made by nlm_sync); any other notebook with sources is refused —
  your decision. Nothing is ever deleted; nlm_sync stops at NotebookLM's 50-source limit.
- When it stops for you, it prints `REFUSED` with what happened and your choices, and readiness shows the same reason
  (not "no notebook yet"). Typical case: a notebook named exactly `<T>` that the bot did not make, too full to add to.
  - A) rename that notebook in NotebookLM (e.g. `VIH old`), then `nlm_update.py <T> --apply` makes a new clean one.
  - B) delete enough sources there yourself, then `nlm_sync.py <T> --apply --allow-nonempty`.
  - `python -X utf8 scripts\nlm_sync.py <T>` (dry run) shows these choices again at any time. After you act,
    **Update NotebookLM** on the card (or `nlm_update.py <T> --apply`) re-checks and clears the 🟡.
- Needs `nlm` on PATH and `nlm login` done by you.
- 🔵 on `nlm_pack` / `nlm_book` = new data waiting for your **Update NotebookLM** (the scheduled daily_run uses `--nlm off`). Not an error; 🟡 there means a choice is waiting for you, 🔴 a failed sync.

## 3. new_stock.py — a stock the lake does not have yet

```
python -X utf8 scripts\new_stock.py BH --list watchlist --nlm ask
python -X utf8 scripts\new_stock.py --stop        # stop after the current step
```

Steps: fetch_set (full history) → fetch_thaivi → fetch_broker (backfill, consensus, pack, export) → rebuild_index →
NotebookLM (`auto` = nlm_update --apply, `ask` = dry run only, `off` = skipped) → readiness.
A failed step does not stop the next ones; a step whose script is already running reports BUSY.
`--list` appends the ticker to `config\watchlist.txt` / `holdlist.txt` (a `.bak` copy is kept). Blacklisted tickers are
refused. One run at a time (`data\new_stock\run.lock`). Log: `logs\new_stock_runs\`.

## 4. On the dashboard

- **Fetch → fetch_set**: *After fetch: NotebookLM* Off / Ask / Auto (`--nlm`). Default Ask.
- **Fetch → new stock**: ticker, *Add to list*, *NotebookLM*, Start / Stop after current step, a step checklist and the log.
- **Readiness card**: under the fetch_set, ThaiVI and new-stock panels when a run has finished (and under fetch_broker
  for the stocks you picked). Lights per check, plus **Rebuild index**, **NotebookLM: preview** (dry run) and
  **Update NotebookLM** (background, log in `logs\nlm_runs\`). More than 8 stocks → one summary line each.
- **Status page**: columns *raw*, *index*, *NotebookLM* per stock.
- **Readiness page**: one stock with every check and the fix buttons, or a whole list as a table of lights.
