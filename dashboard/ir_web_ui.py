"""Fetch page -> Tools tab -> Fetch_IR_web: run scripts/fetch_ir_web.py (company IR page -> lake) from the dashboard."""
import shlex
import time

import streamlit as st

import dash_utils as du
import fetch_ir_web as irw

PREFIX = "fetch_ir_web"
EXAMPLE = {"TASCO": ["https://www.tipcoasphalt.com/presentations-and-webcast/",
                     "https://www.tipcoasphalt.com/investor-relations/publications/presentations-and-webcast/?lang=en"]}


def render():
    with st.container(border=True):
        st.subheader("Fetch_IR_web · fetch_ir_web")
        st.write("Reads the document table on a company's IR web page (Thai and English pages), downloads every PDF to "
                 "a staging cache, and compares it byte-for-byte with the lake. **Dry run** never touches the lake; "
                 "**Apply** copies only the NEW rows: decks → `transcripts\\` as `YYYY-MM-DD_IR_<name>.pdf`, AGM papers → "
                 "`transcripts\\` as `YYYY-MM-DD_AGM_<BE year>_minutes.pdf` (dated by the meeting day read from the "
                 "paper), each with a `.txt` twin (OCR for scans). Google Drive file links are read too. Dates like "
                 "16/11/2569 become 2026-11-16. A page that gives 0 documents says why in the run log.")

        sites = irw.load_sites()
        with st.expander(f"Saved IR URLs · {len(sites)} stocks", icon=":material/bookmarks:"):
            if sites:
                st.dataframe([{"stock": k, "URLs": len(v), "pages": "\n".join(v)} for k, v in sorted(sites.items())],
                             hide_index=True, width="stretch")
                st.caption("Type a stock below to edit its URLs. Stored in `data\\ir_web\\sites.json`.")
            else:
                st.caption("No stock has saved IR URLs yet.")

        t = st.text_input("Ticker", placeholder="TASCO", key="irw_ticker").strip().upper()
        saved = sites.get(t) or EXAMPLE.get(t, [])
        urls_text = st.text_area("IR page URLs (one per line; add both the Thai and English page)",
                                 value="\n".join(saved), key=f"irw_urls_{t}", height=110,
                                 help="Pages that list PDF documents (presentations, reports, news with PDFs).")
        urls = list(dict.fromkeys(u.strip() for u in urls_text.splitlines() if u.strip().startswith("http")))
        bad = [u for u in urls_text.splitlines() if u.strip() and not u.strip().startswith("http")]
        if bad:
            st.warning(f"Ignored (not a web address): {', '.join(b.strip() for b in bad)}", icon=":material/warning:")
        with st.container(horizontal=True):
            changed = bool(t) and urls != sites.get(t, [])
            if st.button("Save URLs", icon=":material/save:", key="irw_save", disabled=not (changed and urls)):
                irw.save_sites(t, urls)
                du.log_action(t, f"dashboard fetch_ir_web save {len(urls)} URLs", True)
                st.toast(f"Saved {len(urls)} IR URLs for {t}", icon=":material/save:")
                st.rerun()
            if st.button("Remove saved URLs", icon=":material/delete:", key="irw_remove", disabled=t not in sites):
                irw.remove_site(t)
                du.log_action(t, "dashboard fetch_ir_web remove URLs", True)
                st.session_state.pop(f"irw_urls_{t}", None)
                st.toast(f"Removed saved IR URLs for {t}", icon=":material/delete:")
                st.rerun()
            if t and t in sites and not changed:
                st.caption("✅ saved")
            elif changed and urls:
                st.caption("Not saved yet (a dry run also saves them).")

        with st.container(horizontal=True, vertical_alignment="bottom"):
            mode = st.segmented_control("Mode", ["Dry run", "Apply"], default="Dry run", key="irw_mode",
                                        help="Dry run: download to staging + plan. Apply: copy the NEW rows.")
            threads = st.select_slider("Parallel downloads", [1, 2, 4, 8], value=4, key="irw_threads",
                                       help="Be polite to small company sites; 8 is the maximum.")
        apply = mode == "Apply"
        plan = irw.read_plan(t) if t else []
        reviewed = False
        if apply:
            if not plan:
                st.warning(f"Run a dry run first for {t or 'this ticker'}.", icon=":material/warning:")
            reviewed = st.toggle("I reviewed the dry run", key="irw_reviewed")

        args = [t] + (["--apply"] if apply else
                      [x for u in urls for x in ("--url", u)] + ["--threads", str(threads)]) + ["--actor", "MANUAL_DASHBOARD"]
        st.code("python -X utf8 scripts\\fetch_ir_web.py " + " ".join(shlex.quote(a) for a in args), language="bash")

        pid = du.background_running(PREFIX)
        blocked = bool(pid) or not t or (apply and (not plan or not reviewed)) or (not apply and not urls)
        if st.button("Start apply" if apply else "Start dry run", type="primary", key="irw_start",
                     icon=":material/play_arrow:", disabled=blocked):
            new_pid, _ = du.start_background("fetch_ir_web.py", *args, log_prefix=PREFIX)
            du.log_action(t, f"dashboard fetch_ir_web {'apply' if apply else 'dry-run'}", True)
            time.sleep(1)
            st.toast(f"fetch_ir_web started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()

    @st.fragment(run_every="5s" if pid else None)
    def ir_web_panel():
        running = du.background_running(PREFIX)
        log = du.newest_log(PREFIX)
        hist = [r for r in du.read_jsonl(du.LOGS / "receipts.jsonl", last=2000)
                if str(r.get("job", "")).startswith("fetch_ir_web")]
        if hist:
            st.subheader("Recent runs", divider="gray")
            st.caption("Every run, from the dashboard or the command line (logs\\receipts.jsonl).")
            st.dataframe([{"time": r["timestamp"].replace("T", " "), "stock": r["target"],
                           "step": r["job"].split()[-1], "status": r["status"], "PDFs": r["fetched"],
                           "new": r["new"], "already in lake": r["duplicate"], "failed": r["failed"],
                           "error": (r.get("errors") or [""])[0]} for r in reversed(hist[-15:])],
                         hide_index=True, width="stretch")
        if not log:
            if not hist:
                st.caption("No IR-web run yet.")
        else:
            with st.expander(f"Last dashboard run log · {'running' if running else 'finished'}",
                             expanded=bool(running)):
                st.code(du.tail(log, 25) or "(empty)", language="text")
        rows = irw.read_plan(t) if t else []
        if not rows:
            return
        st.subheader(f"Plan · {t}", divider="gray")
        counts = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        with st.container(horizontal=True):
            for k, v in sorted(counts.items()):
                st.metric(k, v, border=True)
        statuses = sorted(counts)
        show = st.pills("Status", statuses, selection_mode="multi",
                        default=[s for s in statuses if s != "DUP_LAKE"] or statuses, key="irw_status")
        st.dataframe([{k: r.get(k, "") for k in ("status", "date", "folder", "new_name", "title_en", "category", "note",
                                                 "url")}
                      for r in rows if r["status"] in (show or statuses)],
                     hide_index=True, width="stretch",
                     column_config={"url": st.column_config.LinkColumn("url")})
        st.caption(f"Full table with Thai titles and webcast links: `data\\ir_web\\{t}\\index.csv`")

    ir_web_panel()
