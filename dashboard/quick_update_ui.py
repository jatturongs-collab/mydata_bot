"""SUPERSEDED 2026-11-21 by fetch_sync_ui.py; no longer shown in the sidebar.
Sidebar quick menu (every page): one click updates a stock the lake already has, via scripts/update_stock.py.
What one click runs comes from one saved global preference (data\\update_prefs.json), edited in "Update settings"."""
import time

import streamlit as st

import dash_utils as du
import update_stock as us

PREFIX = "update_stock"
ICONS = {"OK": "✅", "FAILED": "❌", "BUSY": "⏳", "SKIPPED": "➖", "RUNNING": "🔄"}


def _open_readiness(T):
    st.session_state["rd_one"] = T        # readiness page opens on "One stock" by default


def _settings():
    prefs = us.load_prefs()
    with st.expander("Update settings", icon=":material/tune:"):
        with st.form("qu_prefs", border=False):
            fs = st.checkbox("fetch_set quick", prefs["fetch_set_quick"],
                             help="FS, Oppday, transcripts, JUMP+ and factsheets for the last N days. "
                                  "Skips MD&A, FS2, FS3 and One Report.")
            days = st.number_input("Days back", 7, 730, prefs["quick_days"])
            news = st.checkbox("SET news", prefs["set_news"], help="Only news newer than the last run.")
            tv = st.checkbox("ThaiVI", prefs["thaivi"], help="Only new posts since the last cached page.")
            br = st.checkbox("Broker consensus / pack", prefs["broker"])
            nlm = st.segmented_control("NotebookLM", ["off", "ask", "auto"], default=prefs["nlm"],
                                       help="ask = dry run (preview only) · auto = update the notebook")
            if st.form_submit_button("Save", icon=":material/save:", width="stretch"):
                us.save_prefs({"fetch_set_quick": fs, "quick_days": int(days), "set_news": news, "thaivi": tv,
                               "broker": br, "nlm": nlm or "ask"}, actor="MANUAL_DASHBOARD")
                st.toast("Update settings saved", icon=":material/save:")
                st.rerun()
        st.caption("One click runs: " + us.describe(prefs))


def render():
    st.subheader("Quick update", divider="gray")
    pid = us.running_pid()
    T = st.selectbox("Stock", du.tickers_in_lake(), index=None, placeholder="Pick a stock in the lake",
                     key="qu_ticker")
    with st.container(horizontal=True):
        go = st.button(f"Update {T}" if T else "Update", type="primary", icon=":material/sync:", key="qu_go",
                       disabled=bool(pid) or not T, width="stretch")
        stop = st.button("Stop", icon=":material/stop_circle:", key="qu_stop", disabled=not pid)
    if go and T:
        why = us.refusal(T)
        if why:
            st.error(why, icon=":material/block:")
        else:
            new_pid, _ = du.start_background("update_stock.py", T, "--actor", "MANUAL_DASHBOARD", log_prefix=PREFIX)
            for _ in range(20):
                if us.running_pid() or not du.pid_alive(new_pid):
                    break
                time.sleep(0.5)
            st.toast(f"Updating {T} (PID {new_pid})", icon=":material/sync:")
            st.rerun()
    if stop:
        ok, out = du.run_script("update_stock.py", "--stop", "--actor", "MANUAL_DASHBOARD", timeout=60)
        st.toast(out.splitlines()[-1] if out else "stop requested", icon=":material/stop_circle:")

    @st.fragment(run_every="5s" if pid else None)
    def panel():
        running = us.running_pid()
        log = du.newest_log(PREFIX)
        if not log:
            return
        p = du.new_stock_progress(log)
        done = sum(s[2] != "RUNNING" for s in p["steps"])
        head = f"{'🔄 Updating' if running else 'Last update'} **{p['ticker'] or '-'}** · {done}/{p['total']} steps"
        st.markdown(head)
        for n, name, s in p["steps"]:
            st.caption(f"{ICONS.get(s, '')} {name}")
        if not running and p["end"]:
            ok = p["end"].startswith("[done]") and "FAILED" not in p["end"] and "BUSY" not in p["end"]
            if ok:
                st.success("Done", icon=":material/check_circle:")
            else:
                st.warning(p["end"], icon=":material/warning:")
            if p["ticker"] and st.button("Open readiness", icon=":material/fact_check:", key="qu_rd", width="stretch",
                                         on_click=_open_readiness, args=(p["ticker"],)):
                st.switch_page("app_pages/readiness_page.py")
        if pid and not running:              # run just ended: rerun the app once so the 5 s timer stops
            st.rerun(scope="app")

    panel()
    _settings()
