# Intake and routing changes - short design (2026-11-20)

## Why
Agents and NotebookLM can only use what has text and a clear home. The owner wants company-voice material
(AGM, webcast, IR, JUMP+) in transcripts and in the notebook, opinion and own notes kept out of the notebook,
and an Add material page that covers every kind of item the owner actually receives (own notes, CV, guru,
ThaiVI deep dive, pictures from the Snipping Tool).

## Goals
1. Routing (`naming.py` ROUTE, `nlm_packer.py` CATEGORY)
   | Type | Folder | NotebookLM |
   |---|---|---|
   | CV | references\cv\ (was transcripts\cv\) | no (was yes) |
   | MYSELF (new) | references\myself\ | no |
   | THAIVI-deepdive (new) | references\thaivi_deepdive\ | no |
   | GURU (name picker) | references\guru\<name>\ | no |
   | AGM | transcripts\ (was filings\) | yes (new) |
   | IR | transcripts\ | yes (new); files without a period grouped by year |
   | VIDEO / INTERVIEW with "management speaking" (webcast) | transcripts\ | yes (new) |
   | JUMP-plus | transcripts\ | yes (new) |
   RJH's 3 existing CV files: copied to references\cv\, originals left in place; transcripts\cv\ no longer packed.
2. Text twins: a PDF / image written by fetch_set (JUMP+, IR, AGM) or by Add material gets its `.txt` right away
   (`ocr_lake` pdf-text; OCR for scans / images when Tesseract is there).
3. Add material page
   - Type list: Myself (top), then CV, ThaiVI deep dive, Guru, IR, ... ; GURU1 / GURU2 replaced by Guru + a name
     picker (existing folders, or type a new English name).
   - Upload accepts jpg / jpeg / png / webp too.
   - A paste box: Ctrl+V a Snipping Tool picture (custom component, no new package).
4. fetch_set Advanced: "Skip steps" -> "Click to **Skip**" (Skip highlighted) with the note
   "Click to skip: for steps you don't need this run, e.g. JUMP+ and factsheets when you only want the new quarter."

## Non-goals
Broker PDF/JPG flow (4.A, discuss later). Readiness extra checks (still pending). Moving or deleting lake files.

## Approaches (paste box)
- Custom component (`st.components.v2`): one small HTML/JS paste area, image sent as base64. **Picked**: no new
  dependency, fits the form.
- `st.chat_input(accept_file=True)`: pastes files, but it is a chat bar pinned to the page, not a form field.
- Third-party package (streamlit-paste-button): new dependency to install and trust.

## Risks
- Adding IR / AGM / JUMP+ / webcast to the pack makes nlm_pack 🟡 for stocks that have them; one delta source per
  (type, period or year) - TASCO's IR history may push toward NotebookLM's 50-source limit (nlm_sync stops there,
  never deletes).
- Existing GURU1 / GURU2 files keep their names; only new items use Guru.
