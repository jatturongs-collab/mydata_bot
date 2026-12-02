"""Fetch page -> fetch_set tab -> fetch_update: run scripts/fetch_update.py (one quarter, chosen parts) from the
dashboard. Same layout as Tools -> Migration Raw."""
import re
import shlex
import time
from datetime import date

import streamlit as st

import dash_utils as du
import fetch_update as fu
import readiness_ui

PREFIX = "fetch_update"
_STEP = re.compile(r"^### \[(\d+)/(\d+)\] (\S+)", re.M)
_MARK = {True: "✓", False: ""}


def _progress(log):
    text = du.tail(log, 100000)
    steps = _STEP.findall(text)
    done = "### DONE" in text
    if not steps:
        return 0, 0, "", done
    i, n, t = steps[-1]
    return (int(n) if done else int(i) - 1), int(n), t, done


def _latest_summary():
    files = sorted(fu.RUNS_DIR.glob("summary_*.csv")) if fu.RUNS_DIR.is_dir() else []
    if not files:
        return None, []
    rows = du.read_csv(files[-1])
    return files[-1], ([dict(zip(rows[0], r)) for r in rows[1:]] if rows else [])


def _case_table():
    rows = [{"case": str(c), **{fu.PART_LABEL[p]: _MARK[p in parts] for p in fu.PARTS}} for c, parts in fu.CASES.items()]
    rows.append({"case": str(fu.FREE_CASE), fu.PART_LABEL["fs"]: "free choice", fu.PART_LABEL["oppday"]: "",
                 fu.PART_LABEL["report"]: ""})
    st.dataframe(rows, hide_index=True, width="content", alt="Update cases: which parts each case fetches")


def render():
    with st.container(border=True):
        st.subheader("Quarterly update · fetch_update")
        st.write("For a stock the lake already has: fetch one quarter, only the parts of the case you pick. "
                 "SET / Jitta factsheets and JUMP+ are not fetched. Copy-only: existing lake files are never "
                 "replaced. Runs in the background; one run at a time, and not while fetch_set runs.")

        scope = st.segmented_control("Stocks", ["Single", "Multiple"], default="Single", key="fu_scope")
        if scope == "Multiple":
            raw = st.text_input("Tickers, separated by ','", placeholder="VIH,BCH,CHG", key="fu_many")
            tickers = [t.strip().upper() for t in raw.replace(" ", ",").split(",") if t.strip()]
        else:
            tickers = [t.strip().upper() for t in st.text_input("Ticker", placeholder="VIH", key="fu_one").split(",")
                       if t.strip()][:1]

        with st.container(horizontal=True, vertical_alignment="bottom"):
            be_now = date.today().year + 543
            year = st.number_input("Year (B.E.)", min_value=2550, max_value=be_now + 1, value=be_now, key="fu_year")
            quarter = st.segmented_control("Quarter", ["Q1", "Q2", "Q3", "Q4", "Latest"], default="Latest",
                                           key="fu_quarter")
        period = "latest" if quarter in (None, "Latest") else f"{int(year)}{quarter}"

        st.markdown("**Update case**")
        _case_table()
        case = st.segmented_control("Update case", [str(c) for c in range(1, 8)], default="1", key="fu_case",
                                    label_visibility="collapsed")
        free = []
        if case == str(fu.FREE_CASE):
            free = st.pills("Parts to fetch", list(fu.PARTS), selection_mode="multi", format_func=fu.PART_LABEL.get,
                            key="fu_parts") or []
        parts, why = (), ""
        if case:
            try:
                parts = fu.parts_for(int(case), free)
            except ValueError as e:
                why = str(e)
        else:
            why = "Pick an update case."
        if parts:
            st.caption("Fetches: " + " + ".join(fu.PART_LABEL[p] for p in parts))

        nlm = st.segmented_control(
            "After fetch finish: NotebookLM", ["Auto", "Ask"], default="Auto", key="fu_nlm",
            help="Auto = new files are packed as delta sources and uploaded to the stock's notebook (sources are "
                 "added, never deleted). Ask = the readiness card below shows 🔵 nlm_pack (waiting for you); you press Update NotebookLM.")

        args = ([",".join(tickers)] if tickers else []) + ["--period", period, "--case", case or "1"] + \
            (["--parts", ",".join(parts)] if case == str(fu.FREE_CASE) and parts else []) + \
            ["--nlm", (nlm or "Auto").lower(), "--actor", "MANUAL_DASHBOARD"]
        st.code("python -X utf8 scripts\\fetch_update.py " + " ".join(shlex.quote(str(a)) for a in args),
                language="bash")

        pid = du.background_running(PREFIX) or fu.running_pid()
        fs_pid = fu.fetch_set_pid()
        if fs_pid and not pid:
            st.info(f"fetch_set is running (PID {fs_pid}); start fetch_update after it ends.", icon=":material/hourglass:")
        if why and case:
            st.warning(why, icon=":material/warning:")
        with st.container(horizontal=True):
            start = st.button("Start fetch_update", type="primary", icon=":material/cloud_download:", key="fu_start",
                              disabled=bool(pid) or bool(fs_pid) or not tickers or not parts)
            stop = st.button("Stop after current stock", icon=":material/stop_circle:", key="fu_stop",
                             disabled=not pid)
        if start:
            new_pid, _ = du.start_background("fetch_update.py", *args, log_prefix=PREFIX)
            du.log_action(",".join(tickers)[:200], f"dashboard fetch_update case {case} {period}", True)
            with st.spinner("Starting…"):
                for _ in range(20):              # wait (max 10 s) for the run to hold its lock
                    if fu.running_pid() or not du.pid_alive(new_pid):
                        break
                    time.sleep(0.5)
            st.toast(f"fetch_update started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()
        if stop:
            ok, out = du.run_script("fetch_update.py", "--stop", "--actor", "MANUAL_DASHBOARD", timeout=60)
            st.toast(out.splitlines()[-1] if out else "stop requested", icon=":material/stop_circle:")

    @st.fragment(run_every="5s" if pid else None)
    def fetch_update_panel():
        running = du.background_running(PREFIX) or fu.running_pid()
        log = du.newest_log(PREFIX)
        if log:
            done, total, current, finished = _progress(log)
            with st.container(horizontal=True):
                st.metric("Run", "Running" if running else ("Finished" if finished else "Stopped"), border=True)
                st.metric("Stocks done", f"{done} / {total}", border=True)
                st.metric("Current", (current or "-") if running else "-", border=True)
            if total:
                st.progress(done / total)
            st.caption(f"Log: `{log}`")
            with st.expander("Log (last 25 lines)", expanded=bool(running)):
                st.code(du.tail(log, 25) or "(empty)", language="text")
        else:
            st.caption("No fetch_update run from the dashboard yet.")

        path, rows = _latest_summary()     # newest run, from the dashboard or the command line
        if not rows:
            return
        st.subheader("Summary", divider="gray")
        st.caption(f"{path.name} · SUCCESS = new files, no errors · NO_NEW = nothing new published yet · "
                   "PARTIAL = some step printed an error · FAILED / REFUSED = not fetched")
        st.dataframe([{k: r.get(k, "") for k in ("ticker", "status", "new_files", "new_by_type", "nlm_book")}
                      for r in rows], hide_index=True, width="stretch", alt="fetch_update result per stock")
        bad = [r for r in rows if r.get("status") not in ("SUCCESS", "NO_NEW")]
        if bad:
            st.error(f"{len(bad)} stock(s) need a look: " + ", ".join(f"{r['ticker']} {r['status']}" for r in bad),
                     icon=":material/error:")
        pick = st.selectbox("Details for", [r["ticker"] for r in rows], key="fu_pick")
        row = next((r for r in rows if r["ticker"] == pick), None)
        if row:
            errs = [e for e in (row.get("errors") or "").split(" | ") if e]
            if errs:
                st.code("\n".join(errs), language="text")
            else:
                st.caption("No errors.")
        if not running:
            readiness_ui.card([r["ticker"] for r in rows], key="rd_fu")

    fetch_update_panel()
