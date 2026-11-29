"""Fetch page -> Tools tab -> OCR: run scripts/ocr_lake.py (missing .txt twins for lake PDFs and images)."""
import re
import shlex
import time

import streamlit as st

import dash_utils as du
import ocr_lake

PREFIX = "ocr_lake"
_STEP = re.compile(r"^\s+\[(\d+)/(\d+)\] (\S+)\s+(\S+)", re.M)
_KIND_LABEL = {"pdf-text": "PDF with text (no OCR)", "pdf-scan": "Scanned PDF (OCR)", "image": "Image jpg/png (OCR)"}


@st.cache_data(ttl=300, show_spinner=False)
def _ocr_status():
    cmd, langs, msg = ocr_lake.ocr_status()
    return bool(cmd), langs, msg


def _progress(log):
    text = du.tail(log, 100000)
    steps = _STEP.findall(text)
    done = "[done]" in text
    if not steps:
        return 0, 0, "", done
    i, n, _k, path = steps[-1]
    return (int(n) if done else int(i)), int(n), path.split("/")[-1], done


def render():
    with st.container(border=True):
        st.subheader("OCR · ocr_lake")
        st.write("Gives every lake PDF or image that has no `.txt` twin one, so it can be read and searched. "
                 "Scanned PDFs and images are read by OCR (Tesseract, Thai + English); a PDF with a text layer only "
                 "needs its text copied. Create-only: an existing `.txt` is never replaced, originals are not touched. "
                 "Broker papers also get their reading card. Always run a **dry run** first.")
        ok, langs, msg = _ocr_status()
        if ok and langs == "tha+eng":
            st.success(msg, icon=":material/check_circle:")
        elif ok:
            st.warning(msg, icon=":material/warning:")
        else:
            st.warning(f"{msg}. Install Tesseract for Windows with the Thai language (tha) yourself, then reload. "
                       "Until then only 'PDF with text' can run.", icon=":material/warning:")

        scope = st.segmented_control("Stocks", ["Single", "Multiple", "Whole lake"], default="Single", key="ocr_scope")
        tickers = []
        if scope == "Single":
            tickers = [t.strip().upper() for t in st.text_input("Ticker", placeholder="RJH", key="ocr_one").split(",")
                       if t.strip()][:1]
        elif scope == "Multiple":
            tickers = [t.strip().upper() for t in
                       st.text_input("Tickers, separated by ','", placeholder="RJH,VIH", key="ocr_many")
                       .replace(" ", ",").split(",") if t.strip()]
        kinds = st.pills("File kinds", list(ocr_lake.KINDS), default=list(ocr_lake.KINDS), selection_mode="multi",
                         format_func=_KIND_LABEL.get, key="ocr_kinds") or []
        mode = st.segmented_control("Mode", ["Dry run", "Apply"], default="Dry run", key="ocr_mode",
                                    help="Dry run lists the files that would get a .txt; writes nothing.")
        apply = mode == "Apply"

        args = ([",".join(tickers)] if tickers else []) + ["--kinds", ",".join(kinds)] + \
            (["--apply"] if apply else []) + ["--actor", "MANUAL_DASHBOARD"]
        st.code("python -X utf8 scripts\\ocr_lake.py " + " ".join(shlex.quote(str(a)) for a in args), language="bash")

        pid = du.background_running(PREFIX)
        need_tickers = scope != "Whole lake" and not tickers
        if st.button("Start apply" if apply else "Start dry run", type="primary", key="ocr_start",
                     icon=":material/document_scanner:", disabled=bool(pid) or need_tickers or not kinds):
            new_pid, _ = du.start_background("ocr_lake.py", *args, log_prefix=PREFIX)
            du.log_action(",".join(tickers)[:200] or "lake", f"dashboard ocr_lake {'apply' if apply else 'dry-run'}", True)
            time.sleep(1)
            st.toast(f"ocr_lake started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()

    @st.fragment(run_every="5s" if pid else None)
    def ocr_panel():
        running = du.background_running(PREFIX)
        log = du.newest_log(PREFIX)
        if not log:
            st.caption("No OCR run from the dashboard yet.")
            return
        done, total, current, finished = _progress(log)
        with st.container(horizontal=True):
            st.metric("Run", "Running" if running else ("Finished" if finished else "Stopped"), border=True)
            st.metric("Files", f"{done} / {total}", border=True)
            st.metric("Current", (current or "-") if running else "-", border=True)
        if total:
            st.progress(min(done / total, 1.0))
        text = du.tail(log, 100000)
        for line in text.splitlines():
            if line.startswith(("[plan]", "[done]")):
                st.caption(line)
        bad = [l.strip() for l in text.splitlines() if "❌" in l]
        if bad:
            st.error(f"{len(bad)} file(s) failed", icon=":material/error:")
            st.code("\n".join(bad[:50]), language="text")
        st.caption(f"Log: `{log}`")
        with st.expander("Log (last 30 lines)", expanded=bool(running)):
            st.code(du.tail(log, 30) or "(empty)", language="text")

    ocr_panel()
