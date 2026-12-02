"""Fetch page -> Tools tab -> NLM_Update: run scripts/nlm_update.py (stage + upload to NotebookLM) from the dashboard."""
import shlex
import time

import streamlit as st

import dash_utils as du

PREFIX = "nlm_update"


def render():
    with st.container(border=True):
        st.subheader("NLM_Update · nlm_update")
        st.write("Stage filings + transcripts for NotebookLM, then upload to the notebook. Two steps in one: "
                 "**Dry run** shows what will be staged and uploaded without touching the lake or notebook. "
                 "**Apply** stages sources (packer) → uploads to NotebookLM (sync) → verifies.")
        st.caption("ℹ️ Requires `nlm login` done by the owner (once, in terminal). The notebook is named exactly after the ticker.")

        with st.container(horizontal=True, vertical_alignment="bottom"):
            t = st.text_input("Ticker", placeholder="TRT", key="nlm_ticker").strip().upper()
            mode = st.segmented_control("Mode", ["Dry run", "Apply"], default="Dry run", key="nlm_mode",
                                        help="Dry run: plan what to stage/upload. Apply: execute packer + sync.")
            rebuild = st.toggle("Rebuild staged", value=False, key="nlm_rebuild",
                               help="Replace existing staged files (packer --rebuild).")

        apply = mode == "Apply"
        args = [t] + (["--apply"] if apply else []) + (["--rebuild"] if rebuild else []) + ["--actor", "MANUAL_DASHBOARD"]

        st.code("python -X utf8 scripts\\nlm_update.py " + " ".join(shlex.quote(a) for a in args), language="bash")

        pid = du.background_running(PREFIX)
        with st.container(horizontal=True):
            start = st.button("Start apply" if apply else "Start dry run", type="primary", key="nlm_start",
                             disabled=bool(pid) or not t, icon=":material/cloud_upload:")
            stop = st.button("Stop", key="nlm_stop", disabled=not pid, icon=":material/stop_circle:")

        if start:
            new_pid, log = du.start_background("nlm_update.py", *args, log_prefix="nlm_update")
            with st.spinner("Starting…"):
                for _ in range(20):
                    if du.background_running(PREFIX) or not du.pid_alive(new_pid):
                        break
                    time.sleep(0.5)
            st.toast(f"nlm_update {t} started (PID {new_pid})", icon=":material/cloud_upload:")
            st.rerun()

        if stop:
            # Note: nlm_update doesn't have a --stop flag yet; this is a placeholder
            st.toast("Stop requested (no interrupt handler yet)", icon=":material/info:")

        @st.fragment(run_every="5s" if pid else None)
        def nlm_progress_panel():
            pid = du.background_running(PREFIX)
            log = du.newest_log("nlm_update")
            if not log:
                st.caption("No nlm_update run yet.")
                return
            with st.container(horizontal=True):
                st.metric("Status", "Running" if pid else "Finished", border=True)
            st.caption(f"Log: `{log}`")
            st.code(du.tail(log, 25) or "(empty)", language="text")

        nlm_progress_panel()
