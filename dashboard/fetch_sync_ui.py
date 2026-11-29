"""Fetch page -> fetch_set tab -> fetch_sync: check what raw data a stock has, flag missing FS / MD&A / One Report,
then fetch only what is ticked (scripts/fetch_sync.py). A = one stock, B = a list of stocks."""
import time

import streamlit as st

import dash_utils as du
import fetch_sync as fsy
import fetch_update as fu
import readiness_ui
from common import queue, read_list

PREFIX = "fetch_sync"
ICONS = {"OK": "✅", "FAILED": "❌", "BUSY": "⏳", "SKIPPED": "➖", "RUNNING": "🔄"}
NLM_LABEL = {"upload": "Upload", "preview": "Preview", "off": "Off"}
LISTS = {"Holdlist + watchlist": lambda: queue(), "Watchlist": lambda: read_list("watchlist"),
         "Holdlist": lambda: read_list("holdlist"), "All in lake": lambda: du.tickers_in_lake()}
COLS = ("fs", "mda", "report", "oppday", "thaivi", "broker", "news", "nlm")


def _busy():
    """Why a new run cannot start now, or None."""
    if fsy.running_pid():
        return "fetch_sync is running"
    if fu.running_pid():
        return "fetch_update is running"
    if fu.fetch_set_pid():
        return "fetch_set is running"
    return None


def _start(*args):
    pid, _log = du.start_background("fetch_sync.py", *args, "--actor", "MANUAL_DASHBOARD", log_prefix=PREFIX)
    for _ in range(20):
        if fsy.running_pid() or not du.pid_alive(pid):
            break
        time.sleep(0.5)
    st.toast(f"fetch_sync started (PID {pid})", icon=":material/sync:")
    st.rerun()


def _nlm_default(rows):
    nlm = next((r for r in rows if r["key"] == "nlm"), None)
    return "off" if nlm and nlm["light"] == fsy.GREEN else "upload"


# ---------------------------------------------------------------- A: one stock
def _one_stock(busy):
    st.subheader("A · One stock", divider="gray")
    T = st.selectbox("Stock", du.tickers_in_lake(), index=None, placeholder="Pick a stock in the lake", key="fsy_one")
    if not T:
        return
    why = fsy.refusal(T)
    if why:
        st.error(why, icon=":material/block:")
        return
    rows = fsy.status(T)
    bad = fsy.errors(rows)
    if bad:
        st.error("\n".join(f"- **{r['label']}**: {r['text']}" for r in bad), title="Required data missing",
                 icon=":material/error:")
    else:
        st.success("FS, MD&A and One Report are all in the lake.", icon=":material/check_circle:")
    pre = fsy.default_choice(rows)
    data = [{"": r["light"], "item": r["label"], "kind": "Required" if r["required"] else "Optional",
             "detail": r["text"], "fetch": r["key"] in pre} for r in rows if r["key"] != "nlm"]
    edited = st.data_editor(data, key=f"fsy_ed_{T}", hide_index=True, disabled=["", "item", "kind", "detail"],
                            column_order=["fetch", "", "item", "kind", "detail"],
                            alt=f"Raw data status of {T} with a tick box per fetch",
                            column_config={"": st.column_config.TextColumn(width=40),
                                           "fetch": st.column_config.CheckboxColumn("Fetch", width=70)})
    keys = [r["key"] for r in rows if r["key"] != "nlm"]
    chosen = [k for k, e in zip(keys, edited) if e["fetch"]]
    nlm_row = next(r for r in rows if r["key"] == "nlm")
    st.caption(f"{nlm_row['light']} NotebookLM · {nlm_row['text']}")
    nlm = st.segmented_control("After the fetch: NotebookLM", list(NLM_LABEL), format_func=NLM_LABEL.get,
                               default=_nlm_default(rows), key=f"fsy_nlm_{T}",
                               help="Upload = pack new lake files and add them to the stock's notebook (never deletes). "
                                    "Preview = show what would be uploaded.") or "off"
    with st.container(horizontal=True):
        go = st.button(f"Run for {T}", type="primary", icon=":material/sync:", key="fsy_go",
                       disabled=bool(busy) or (not chosen and nlm == "off"))
        stop = st.button("Stop", icon=":material/stop_circle:", key="fsy_stop", disabled=not fsy.running_pid())
    st.caption("Runs: " + " → ".join(n for n, s, _ in fsy.steps(T, set(chosen), nlm, "X") if s))
    if go:
        _start(T, "--do", ",".join(chosen) or "none", "--nlm", nlm)
    if stop:
        ok, out = du.run_script("fetch_sync.py", "--stop", "--actor", "MANUAL_DASHBOARD", timeout=60)
        st.toast(out.splitlines()[-1] if out else "stop requested", icon=":material/stop_circle:")


# ---------------------------------------------------------------- B: a list of stocks
def _many(busy):
    st.subheader("B · List of stocks", divider="gray")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        which = st.segmented_control("List", list(LISTS), default="Holdlist + watchlist", key="fsy_list") \
            or "Holdlist + watchlist"
        check = st.button("Check all", icon=":material/fact_check:", key="fsy_check")
    if check:
        lake = set(du.tickers_in_lake())
        out = []
        with st.spinner("Checking…"):
            for T in LISTS[which]():
                if T not in lake:
                    continue
                rows = {r["key"]: r for r in fsy.status(T)}
                out.append({"stock": T, **{k: rows[k]["light"] for k in COLS},
                            "missing": sum(1 for k in fsy.REQUIRED if rows[k]["light"] == fsy.RED),
                            "_todo": bool(fsy.default_choice(rows.values())),
                            "_empty": "no filings yet" in rows["fs"]["text"]})
        out.sort(key=lambda r: (-r["missing"], r["stock"]))
        st.session_state["fsy_rows"] = {"list": which, "rows": out}
    res = st.session_state.get("fsy_rows")
    if not res:
        st.caption("Check all reads the lake only (no network).")
        return
    rows = res["rows"]
    st.dataframe([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows], hide_index=True,
                 alt=f"Raw data lights per stock for {res['list']}",
                 column_config={"fs": "FS", "mda": "MD&A", "report": "One Report", "oppday": "Oppday",
                                "thaivi": "ThaiVI", "broker": "Broker", "news": "SET news", "nlm": "NotebookLM",
                                "missing": st.column_config.NumberColumn("Required missing")})
    n_bad = sum(1 for r in rows if r["missing"])
    todo = [r["stock"] for r in rows if r["_todo"]]
    st.caption(f"{len(rows)} stocks · {n_bad} with required data missing · {len(todo)} with something to fetch")
    empty = [r["stock"] for r in rows if r.get("_empty")]
    if empty:
        st.warning(f"{len(empty)} stocks have no filings in the lake at all ({', '.join(empty[:12])}"
                   f"{' …' if len(empty) > 12 else ''}). fetch_sync fetches one quarter only; for a full history use "
                   "Fetch -> new stock.", icon=":material/info:")
    inc = st.pills("Also fetch when behind (optional)", ["oppday", "thaivi", "broker", "news"],
                   default=["oppday", "thaivi", "broker"], selection_mode="multi", key="fsy_inc",
                   format_func={"oppday": "Oppday", "thaivi": "ThaiVI", "broker": "Broker", "news": "SET news"}.get)
    nlm = st.segmented_control("After the fetch: NotebookLM", list(NLM_LABEL), format_func=NLM_LABEL.get,
                               default="upload", key="fsy_nlm_many") or "off"
    if st.button(f"Fetch what's missing ({len(todo)} stocks)", type="primary", icon=":material/sync:",
                 key="fsy_go_many", disabled=bool(busy) or not todo):
        _start(",".join(todo), "--do", "auto", "--include", ",".join(inc or []) or "none", "--nlm", nlm)


# ---------------------------------------------------------------- progress (both sections)
def _progress():
    pid = fsy.running_pid()

    @st.fragment(run_every="5s" if pid else None)
    def panel():
        running = fsy.running_pid()
        log = du.newest_log(PREFIX)
        if not log:
            return
        p = du.new_stock_progress(log)
        seen = p.get("tickers", [])
        with st.container(border=True):
            done = sum(s[2] != "RUNNING" for s in p["steps"])
            st.markdown(f"{'🔄 Running' if running else 'Last run'} **{p['ticker'] or '-'}**"
                        + (f" (stock {len(seen)})" if len(seen) > 1 else "") + f" · {done}/{p['total']} steps")
            st.caption(" · ".join(f"{ICONS.get(s, '')} {name}" for _n, name, s in p["steps"]))
            errs = [l for l in du.tail(log, 400).splitlines() if l.startswith("[error] still missing")]
            if not running and errs:
                st.error("\n".join(errs), title="Still missing after the run", icon=":material/error:")
            elif not running and p["end"]:
                st.caption(p["end"])
            with st.expander("Log"):
                st.code(du.tail(log, 40), language="text")
            if not running and seen:
                readiness_ui.card(seen, key="fsy")
        if pid and not running:
            st.rerun(scope="app")

    panel()


def render():
    st.caption("Checks what the lake already has for a stock. FS, MD&A and the One Report are required: missing = "
               "red error. Oppday, ThaiVI, broker and SET news are optional. Then fetches only what you tick.")
    busy = _busy()
    if busy:
        st.info(f"{busy}: a new run can start when it ends.", icon=":material/hourglass_top:")
    _progress()
    _one_stock(busy)
    _many(busy)
