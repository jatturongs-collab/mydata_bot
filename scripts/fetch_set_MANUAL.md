# fetch_set.py — Manual

Fetches Thai-listed-company documents (SET / SEC iDisc / Jitta) into a local staging folder, builds clean Markdown
from them, then publishes the result to `D:\data_lake\TH\<TICKER>\{filings,transcripts,references}` under the lake
naming standard (names come only from `make_name()` in `scripts\naming.py`).

Run with UTF-8: `python -X utf8 scripts\fetch_set.py ...`

## 1. Input: what to fetch

Tickers and `.txt` files can be mixed freely. Order is kept, duplicates are dropped, names are upper-cased.

```bash
python -X utf8 scripts/fetch_set.py VIH                 # one ticker
python -X utf8 scripts/fetch_set.py VIH BCH CHG         # several, space separated
python -X utf8 scripts/fetch_set.py VIH,BCH,CHG         # several, comma separated
python -X utf8 scripts/fetch_set.py watchlist.txt       # tickers from a file
python -X utf8 scripts/fetch_set.py watchlist.txt PR9   # file + extra tickers
python -X utf8 scripts/fetch_set.py -f a.txt b.txt      # --file also takes several files
```

**Ticker file format**: one ticker per line. Blank lines and lines starting with `#` are ignored. Only the first
word on a line is used (`CHG,RJH` on one line gives only `CHG`).

**Batch behaviour**: tickers run one after another. A failure on one ticker is printed and the batch continues; the
run ends with a list of failed tickers and exit code 1 (0 if all succeeded). All flags apply to every ticker.

## 2. What it fetches (per ticker)

| Step | Source | Staging folder (`data\staging\<TICKER>\set\...`) | Lake routing |
|---|---|---|---|
| SET factsheet, Jitta factsheet | set.or.th API, jitta | `md\factsheets\` | references |
| FS - SEC statements (default 20 quarters) | SEC iDisc zips | `fs\FS_<yyyymm>_<id>\` | filings |
| MD&A (Thai + English) | SET news PDFs | `mda\MDA_Year<BE>_Q<n>[_en].pdf/.md` | filings |
| FS2 - quarterly statements from SET news | SET news | `fs2\FS2_Year<BE>_Q<n>\` | filings |
| FS3 - annual statements from SET news | SET news | `fs3\FS3_Year<BE>_...\` | filings |
| 56-1 One Report / annual report | SET | `annual-report\` | filings |
| Opportunity Day slides + YouTube links | SET | `oppday\` | transcripts |
| Oppday transcripts (YouTube subtitles, yt-dlp) | YouTube | `oppday_t\` | transcripts |
| JUMP+ documents | SET | `jump-plus\` | references |

Derived files rebuilt after fetching: `md\raw\combined_*.md`, `md\mda\` (clean MD&A per quarter, ESG-only pages
removed), `md\index.json`, `md\MANIFEST.md`, `md\finance_summary.md`.

## 3. If the data already exists: does it check and download again?

**Short answer: mostly it downloads again.** Only some steps check first. There is no global "already have it, skip"
logic.

| Step | When files already exist |
|---|---|
| SET / Jitta factsheet | **Skipped** if the file exists and is over 200 bytes. Refetched with `--overwrite`, and always refetched in `--period` mode. |
| SEC statements (FS) | **Downloaded again every run** for the requested periods, and unzipped over the existing folder (same-named files are overwritten). |
| MD&A (Thai + English) | **Downloaded again**; the PDF and `.md` with the same name are overwritten. |
| FS2 / FS3 | **Downloaded again**; unzipped over the existing folder. |
| One Report / annual report | **Checked by content**: a PDF byte-identical to one already on disk is skipped. Existing `.md` files are not re-extracted. |
| Oppday slides | **Downloaded again**; PDF and `.md` overwritten. |
| Oppday transcripts | **Skipped** if the transcript exists, unless `--overwrite`. |
| JUMP+ | **Downloaded again**; PDF and `.md` overwritten. |
| Combined / index / manifest files | Always **rebuilt from everything on disk**, so they never shrink to just the current run. |
| Publish to data_lake | **Copy-only, never overwrites or deletes.** Only files with status NEW (not yet in the lake) are copied, then hash-verified. Files already in the lake are left alone. Uncertain dates/periods go to `data_lake\etc\_migration\needs_decision_thstock.csv`. |

Consequences:

- Re-running a ticker costs network time and re-downloads staging files, but **the data lake is not damaged**:
  already-published files are never replaced, only new ones are added.
- The "overwrite" in staging happens because the staging folder is a scratch area (see section 5). It is cleaned
  after publishing, so in the normal flow there is usually nothing in staging to collide with.
- To avoid needless re-downloading of a whole ticker, use `--period` (section 4) or the `--skip-*` flags.
- Note for the fetch-zone rule "create / append, never overwrite": the lake step follows it; the staging step does
  not (the staging folder is outside `D:\data_lake`, and is not part of the lake).

## 4. Options

**Scope**

| Flag | Effect |
|---|---|
| `--period 2569Q2` | Fetch only that quarter and merge it into the existing combined files. Also accepts `2026Q2`, `Q2/2569`, `2569_Q2`, `latest`. Skips One Report, JUMP+, transcripts (add `--with-reports`, `--with-jump-plus`, `--with-transcripts`). FS3 is fetched only for Q4. Refreshes factsheets. |
| `--quick` | Routine update, in order: SEC FS, Oppday slides, transcripts, JUMP+, SET + Jitta factsheets for the last `--quick-days` days (default 90); then the `--rebuild-md` step; then publish to the lake. **Not fetched:** MD&A, FS2, FS3, One Report (use `--period` or a normal run). Details below. |
| `--quick-days N` | Window for `--quick` (default 90) |
| `--fs-periods N` | SEC FS quarters (default 20) |
| `--fs2-quarters N` | FS2 quarters (default 2) |
| `--fs3-years N` | FS3 years (default 5) |
| `--mda-years N` | MD&A years (default 5; SET returns nothing beyond about 5) |
| `--oppday-years N` | Oppday years (default all) |
| `--limit N` | Max number of transcripts |
| `--mda-lang th\|en\|both` | MD&A language (default both) |
| `--annual-lang en\|th\|both` | One Report language used in the combined file (default th) |
| `--annual-full` | Keep the whole One Report (governance, financials, ESG) |

**How `--quick` limits each step**

- SEC FS: filings from the cutoff **month** onward (SEC paths carry only year+month, so a few days before the cutoff can be included).
- Oppday slides and transcripts: events dated on/after the cutoff (transcript lines without a date are skipped).
- JUMP+: the page has no dates, so every file already on disk is skipped and only new ones are downloaded.
- Factsheets (SET, Jitta): always refreshed.
- Then `rebuild-md` runs on everything on disk (Thai repair, `md\mda`, combined files, `index.json`, manifest) and the lake publish follows (unless `--no-lake`).
- `--skip-*` flags still apply on top of `--quick`. Example: `fetch_set.py VIH BCH --quick`, or `--quick --quick-days 180`.

**Skip a step**: `--skip-fs --skip-fs2 --skip-fs3 --skip-mda --skip-reports --skip-oppday --skip-transcripts
--skip-jump-plus --skip-set-factsheet --skip-jitta`; `--factsheets-only` fetches only factsheets.

**Existing files**: `--overwrite` forces factsheets and transcripts to refetch (other steps already refetch).

**Offline re-processing**: `--rebuild-md` does no download; it re-extracts PDFs already on disk (Thai text repair),
rebuilds `md\mda`, combined files and index. Add `--ocr` for scanned PDFs (needs Tesseract tha+eng),
`--names-dry-run` to preview One Report renames.

**Output location and lake**

| Flag | Effect |
|---|---|
| `--out DIR` | Root folder instead of the default staging folder |
| `--no-lake` | Fetch only, do not publish to data_lake |
| `--lake-dry-run` | Print the lake file names that would be created, copy nothing |
| `--keep-staging` | Keep the staging files after publishing |
| `--clean-staging` | After the lake copy, delete staged files whose lake copy re-hashes identical (for non-default staging) |
| `--headful` | Show the browser window |

## 5. Staging and the lake

> After a run, the console line `data_lake naming (copy): <T>  items=N new=M` says how many files reached the lake.
> New stock / Update stock and what went wrong with TRT: [doc/new_stock_GUIDE.md](../doc/new_stock_GUIDE.md).

1. Raw files land in `D:\.AI\mydata_bot\data\staging\<TICKER>\` (or `$THSTOCK`, or `--out`).
2. Unless `--no-lake`, new files are copied to `D:\data_lake\TH\<TICKER>\{filings,transcripts,references}` with names
   like `YYYY-MM-DD_<TYPE>_<PERIOD>[_subtype][_vN].<ext>`, each copy verified by SHA-256.
3. With the default staging folder, staged files are deleted after a verified copy (`--keep-staging` to prevent).
   Never deleted: link/pointer items, truncated files, files needing a decision.
4. Mapping and decisions are appended to `D:\data_lake\etc\_migration\mapping_thstock.csv` and
   `needs_decision_thstock.csv`; the activity is recorded in `logs\activity_audit.jsonl`.

## 6. Typical commands

```bash
# New ticker, everything
python -X utf8 scripts/fetch_set.py VIH

# After a quarterly filing: only that quarter, several tickers
python -X utf8 scripts/fetch_set.py VIH BCH CHG --period 2569Q3

# Just refresh factsheets for a list
python -X utf8 scripts/fetch_set.py watchlist.txt --factsheets-only --overwrite

# See what would be published, copy nothing
python -X utf8 scripts/fetch_set.py VIH --lake-dry-run

# Fetch without publishing
python -X utf8 scripts/fetch_set.py VIH --no-lake
```

## 7. Politeness and limits

- Uses an honest browser User-Agent for SET and a descriptive one for SEC; there is no bot evasion or captcha
  handling. SEC iDisc may refuse plain HTTP clients, in which case the script falls back to a real browser request.
- Large batches take a long time (browser + many PDFs per ticker). Prefer `--period` for routine updates.
- Needs: `playwright`, `requests`, `pymupdf` (or `pypdf`), `yt-dlp` for transcripts, LibreOffice for legacy
  `.doc/.xls` conversion (optional), Tesseract for `--ocr` (optional).
