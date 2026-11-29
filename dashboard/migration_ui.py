"""Fetch page -> Tools tab -> Migration Raw: run scripts/migrate_thstock.py (Thstock -> lake) from the dashboard."""
import re
import shlex
import time

import streamlit as st

import dash_utils as du

PREFIX = "migrate_thstock"
_STEP = re.compile(r"^### \[(\d+)/(\d+)\] (\S+)", re.M)


@st.cache_data(ttl=600, show_spinner=False)
def _candidates():
    return du.migration_candidates()


def _progress(log):
    text = du.tail(log, 100000)
    steps = _STEP.findall(text)
    done = "### DONE" in text
    if not steps:
        return 0, 0, "", done
    i, n, t = steps[-1]
    return (int(n) if done else int(i) - 1), int(n), t, done



def render():
    with st.container(border=True):
        st.subheader("Migration Raw · migrate_thstock")
        st.write("Copies a stock's old research files from Thstock (Google Drive) into the lake, named and sorted by "
                 "`naming.py`. Copy-only: existing lake files are never replaced, same-content files are skipped, "
                 "and MANIFEST.md / INDEX.csv are rebuilt after an apply. Always run a **dry run** first and read it.")

        scope = st.segmented_control("Stocks", ["Single", "Multiple", "Not migrated yet"], default="Single",
                                     key="mig_scope")
        tickers = []
        if scope == "Single":
            tickers = [t.strip().upper() for t in st.text_input("Ticker", placeholder="TASCO", key="mig_one").split(",")
                       if t.strip()][:1]
        elif scope == "Multiple":
            tickers = [t.strip().upper() for t in
                       st.text_input("Tickers, separated by ','", placeholder="ADVANC,WHA,ICHI", key="mig_many")
                       .replace(" ", ",").split(",") if t.strip()]
        elif scope == "Not migrated yet":
            cands = _candidates()
            tickers = st.multiselect("Lake stocks with no Thstock migration yet", cands, default=cands, key="mig_cands")
            st.caption(f"{len(cands)} lake stocks have never been migrated.")

        with st.container(horizontal=True, vertical_alignment="bottom"):
            mode = st.segmented_control("Mode", ["Dry run", "Apply"], default="Dry run", key="mig_mode",
                                        help="Dry run writes only logs\\plan_<T>.csv. Apply copies the NEW rows.")
            pdf = st.segmented_control("PDF storage", ["Copy", "Auto", "Link"], default="Copy", key="mig_pdf",
                                       help="Copy = real PDF in the lake (owner rule). Auto = bulky/opinion PDFs as "
                                            "pointer files. Link = every PDF as a pointer file.")
        apply = mode == "Apply"
        missing_plan = [t for t in tickers if not du.plan_exists(t)]
        reviewed = False
        if apply:
            if missing_plan:
                st.warning(f"Run a dry run first for: {', '.join(missing_plan)}", icon=":material/warning:")
            reviewed = st.toggle("I reviewed the dry run", key="mig_reviewed")

        args = ([",".join(tickers)] if tickers else []) + ["--pdf", (pdf or "Copy").lower()] + \
            (["--apply"] if apply else []) + ["--actor", "MANUAL_DASHBOARD"]
        st.code("python -X utf8 scripts\\migrate_thstock.py " + " ".join(shlex.quote(str(a)) for a in args),
                language="bash")

        pid = du.background_running(PREFIX)
        blocked = bool(pid) or not tickers or (apply and (bool(missing_plan) or not reviewed))
        if st.button("Start apply" if apply else "Start dry run", type="primary", key="mig_start",
                     icon=":material/play_arrow:", disabled=blocked):
            new_pid, _ = du.start_background("migrate_thstock.py", *args, log_prefix=PREFIX)
            du.log_action(",".join(tickers)[:200], f"dashboard migrate_thstock {'apply' if apply else 'dry-run'}", True)
            _candidates.clear()
            time.sleep(1)
            st.toast(f"migrate_thstock started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()

    @st.fragment(run_every="5s" if pid else None)
    def migration_panel():
        running = du.background_running(PREFIX)
        log = du.newest_log(PREFIX)
        if not log:
            st.caption("No migration run from the dashboard yet.")
            return
        done, total, current, finished = _progress(log)
        with st.container(horizontal=True):
            st.metric("Run", "Running" if running else ("Finished" if finished else "Stopped"), border=True)
            st.metric("Stocks done", f"{done} / {total}", border=True)
            st.metric("Current", current or "-", border=True)
        if total:
            st.progress(done / total)
        with st.expander("Log (last 25 lines)", expanded=bool(running)):
            st.code(du.tail(log, 25) or "(empty)", language="text")

        path, rows = du.latest_migrate_summary()
        if not rows:
            return
        st.subheader("Summary", divider="gray")
        st.caption(f"{path.name} · one row per stock. new = files to copy (dry run) or copied (apply).")
        st.dataframe(rows, hide_index=True, width="stretch")
        if any(str(r.get("truncated", "0")) not in ("", "0") for r in rows):
            st.info("Truncated = the file is not fully downloaded from Google Drive. Make it available offline in "
                    "Drive, then run again.", icon=":material/cloud_off:")

        pick = st.selectbox("Plan details for", [r["ticker"] for r in rows], key="mig_pick")
        plan = du.plan_rows(pick) if pick else []
        if plan:
            statuses = sorted({p["status"] for p in plan})
            show = st.pills("Status", statuses, selection_mode="multi",
                            default=[s for s in statuses if s in ("NEW", "TRUNCATED", "NEEDS")] or statuses,
                            key="mig_status")
            st.dataframe([{k: p[k] for k in ("status", "folder", "new_name", "origin", "note")}
                          for p in plan if p["status"] in (show or statuses)],
                         hide_index=True, width="stretch")

    migration_panel()
