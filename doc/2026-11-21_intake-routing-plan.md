# Intake and routing - Implementation Plan

> Executed natively in the owner's session (owner: "Approve, build it").

**Goal:** route CV / Myself / ThaiVI deep dive / Guru to references (not packed); AGM / IR / webcast / JUMP+ to transcripts and packed; text twins on intake; Add material types + images + paste box; fetch_set "Click to Skip".
**Spec:** `doc/2026-11-20_intake-routing-design.md`

## Global constraints
- File names only via `naming.make_name()`; lake is create-only (never overwrite / move / delete).
- Python run with `-X utf8`; every action audited (existing Receipt / audit helpers).

## Review focus
1. Old manifests: adding categories must not rename or change sources already staged (delta adds only).
2. Periodless names (IR / AGM / VIDEO / INTERVIEW) must parse; FS / MDA / One-Report / Oppday without a period stay "off-standard".
3. `.md` cards / `.link.md` never packed; `.md` text accepted only for Oppday / IR / AGM / VIDEO / INTERVIEW.
4. Guru name typed by the owner: English letters / digits / `-` / `_` only.
5. Pasted image with no file name gets a stable name and `.png`.

### Task 1: naming routes + types (`scripts/naming.py`, `tests/test_naming_routes.py`)
- TYPES += `MYSELF`, `THAIVI-deepdive`; ROUTE: `CV`->`references/cv`, `MYSELF`->`references/myself`,
  `THAIVI-deepdive`->`references/thaivi_deepdive`, `AGM`->`transcripts`.
- Tests: `folder_for` for each; self-test asserts updated.

### Task 2: packer categories (`scripts/nlm_packer.py`, `tests/test_nlm_packer.py`)
- `CATEGORY` = FS, MDA, One-Report, Oppday, JUMP-plus, IR, AGM, VIDEO->Webcast, INTERVIEW->Webcast; drop CV and `SUBDIRS`.
- `PERIODLESS = {"IR","AGM","VIDEO","INTERVIEW"}`: `parse()` accepts no period for these; period = BE year of the file date.
- `.md` accepted as text for `MD_TEXT = {"Oppday","IR","AGM","VIDEO","INTERVIEW"}`.
- `build()` iterates an ordered `CAT_ORDER` instead of the hard-coded tuple.
- Tests: periodless IR parses to period "2558"; `FS` without period -> None; CV in transcripts/cv not collected; JUMP-plus txt collected; VIDEO .md in transcripts collected as Webcast.

### Task 3: text twins on intake (`scripts/ocr_lake.py`, `scripts/fetch_set.py`, `scripts/add_item.py`)
- `ocr_lake.twin_for(path, log=print) -> str` : make the twin for one file if missing (OCR kinds only when Tesseract is there); returns status.
- fetch_set `publish_to_lake`: after copy, `ocr_lake` pdf-text twins for the symbol (before rebuild_index).
- add_item: after writing a pdf / image, `twin_for(dest)`.
- Test: `twin_for` on a text PDF writes `.txt`; second call returns `exists`.

### Task 4: CV copy (one-off, `scripts/copy_cv_to_references.py`)
- Copies `TH/*/transcripts/cv/*` to `references/cv/` (create-only, hash verified, audited), then rebuild_index for touched stocks. Dry run by default.

### Task 5: Add material (`scripts/add_item.py`, `dashboard/app_pages/add.py`, `dashboard/paste_image.py`)
- ALLOWED += MYSELF, CV, THAIVI-deepdive, GURU, IR, AGM. `--guru NAME` for GURU -> `references/guru/<name>`, slug = name. MYSELF card tier `own-view`; CV `management-claims`.
- Page Type list: Myself first, then CV, ThaiVI deep dive, Guru, IR, AGM, PAPER ...; Guru shows a name picker (existing folders + new name). Uploader types += jpg, jpeg, png, webp. Paste box (components v2) gives PNG bytes used when no upload.

### Task 6: fetch_set skip label (`dashboard/app_pages/fetch.py`)
- Pills label "Click to :orange-background[**Skip**]", caption "Click to skip: for steps you don't need this run, e.g. JUMP+ and factsheets when you only want the new quarter."

### Task 7: verify
- `python -X utf8 -m pytest -q` all pass; `python -X utf8 scripts/naming.py`; open the dashboard Add and Fetch pages.
