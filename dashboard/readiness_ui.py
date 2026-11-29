"""Streamlit pieces for readiness (scripts/readiness.py): the per-stock card with Fix buttons, used by the Fetch page,
the Readiness page and the new-stock tab."""
import streamlit as st

import dash_utils as du
import readiness

MAX_CARDS = 8


def _fix_buttons(T, rows, key):
    by = {r["check"]: r for r in rows}
    with st.container(horizontal=True):
        if by.get("index", {}).get("fix"):
            if st.button("Rebuild index", icon=":material/sync:", key=f"{key}_idx_{T}"):
                with st.spinner(f"Rebuilding the index of {T}…"):
                    ok, out = du.run_script("rebuild_index.py", T, timeout=900)
                du.log_action(T, "rebuild_index_from_dashboard", ok)
                st.toast(out.splitlines()[-1] if out else ("done" if ok else "failed"),
                         icon=":material/check_circle:" if ok else ":material/error:")
                st.rerun()
        nlm_todo = any(by.get(k, {}).get("fix") == "nlm_update" for k in ("nlm_pack", "nlm_book"))
        if nlm_todo:
            if st.button("NotebookLM: preview", icon=":material/visibility:", key=f"{key}_nlmdry_{T}",
                         help="Dry run: what would be staged and uploaded. Changes nothing."):
                with st.spinner("Checking…"):
                    ok, out = du.run_script("nlm_update.py", T, "--actor", "MANUAL_DASHBOARD", timeout=600)
                st.session_state[f"{key}_nlmout_{T}"] = out
            nlm_pid = du.nlm_running()
            if st.button("Update NotebookLM", type="primary", icon=":material/upload:", key=f"{key}_nlm_{T}",
                         disabled=bool(nlm_pid), help="Stage new lake files and upload them to the notebook "
                                                      "(adds sources, never deletes). Runs in the background."):
                pid, log = du.start_background("nlm_update.py", T, "--apply", "--actor", "MANUAL_DASHBOARD",
                                               log_prefix="nlm")
                st.toast(f"NotebookLM update for {T} started (PID {pid})", icon=":material/rocket_launch:")
    out = st.session_state.get(f"{key}_nlmout_{T}")
    if out:
        with st.expander(f"NotebookLM preview for {T}", expanded=True):
            st.code(out[-6000:], language="text")


def table(rows):
    st.dataframe([{"": r["light"], "check": r["check"], "detail": r["text"], "fix": r["fix"] or ""} for r in rows],
                 hide_index=True, alt="Readiness checks with status light, detail and suggested fix",
                 column_config={"": st.column_config.TextColumn(width=40)})


def card(tickers, key):
    """Readiness for the stocks of a finished run. More than MAX_CARDS -> one summary line each."""
    tickers = [t for t in dict.fromkeys(t.upper() for t in tickers if t)]
    if not tickers:
        return
    st.markdown("**Readiness after this run**")
    if len(tickers) > MAX_CARDS:
        st.dataframe([{"stock": T, **readiness.summary(T)} for T in tickers], hide_index=True,
                     alt="Readiness lights per stock: raw data, index, NotebookLM")
        st.caption("Open the Readiness page for the details and the fix buttons.")
        return
    for T in tickers:
        rows = readiness.check(T)
        light = readiness.worst([r["light"] for r in rows])
        with st.expander(f"{light} {T}", expanded=len(tickers) == 1):
            table(rows)
            _fix_buttons(T, rows, key)
    nlm_log = du.newest_log("nlm")
    if du.nlm_running() and nlm_log:
        st.caption(f"NotebookLM update running · log `{nlm_log}`")
        st.code(du.tail(nlm_log, 8), language="text")


def detail(T, key):
    """Full checks + fix buttons for one stock (Readiness page)."""
    rows = readiness.check(T)
    table(rows)
    _fix_buttons(T, rows, key)
