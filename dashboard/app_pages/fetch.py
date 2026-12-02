import streamlit as st

import dash_utils as du
import fetch_sync_ui
import fetch_update_ui
import fetch_web_ui
import ir_web_ui
import migration_ui
import nlm_ui
import ocr_ui
import readiness_ui
import tisco_ui
from common import queue

st.title("Fetch")
st.caption("One button per job. Every run ends with a receipt (fetched · new · duplicate · failed · verified). "
           "Nothing here uses AI tokens.")

tab_set, tab_thaivi, tab_broker, tab_new, tab_tools = st.tabs(
    [":material/account_balance: fetch_set", ":material/forum: fetch_thaivi", ":material/article: fetch_broker",
     ":material/add_circle: new stock", ":material/build: Tools"],
    key="fetch_tab")
st.html("""<style>
.st-key-fetch_tab [role="tablist"] { gap: 0.75rem; padding: 0.5rem 0.25rem 0.75rem; }
.st-key-fetch_tab [role="tab"] {
    border: 1px solid rgba(128, 128, 128, 0.45); border-radius: 0.6rem;
    padding: 0.6rem 1.2rem; height: auto; transition: box-shadow 0.15s, transform 0.15s;
}
.st-key-fetch_tab [role="tab"], .st-key-fetch_tab [role="tab"] p { font-size: 2rem; }
.st-key-fetch_tab [role="tab"]:hover { box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15); }
.st-key-fetch_tab [role="tab"]:active { transform: translateY(1px); }
.st-key-fetch_tab [role="tab"][aria-selected="true"] {
    border-color: currentColor; box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);
}
/* sub-tabs inside fetch_set (fetch_set | fetch_update | fetch_sync): smaller so all three fit */
.st-key-fetch_tab .st-key-fetch_set_sub [role="tab"], .st-key-fetch_tab .st-key-fetch_set_sub [role="tab"] p {
    font-size: 1.25rem;
}
.st-key-fetch_tab .st-key-fetch_set_sub [role="tab"] { padding: 0.4rem 0.9rem; }
</style>""")

with tab_set:
    sub_set, sub_upd, sub_sync = st.tabs([":material/account_balance: fetch_set", ":material/update: fetch_update",
                                          ":material/sync: fetch_sync"], key="fetch_set_sub")
    with sub_set:
        with st.container(border=True):
            import shlex
            import time
            from datetime import date
            from pathlib import Path

            import fetch_set as fs
            from common import read_list, ticker_dir
            from fetch_thaivi import blacklist

            st.subheader("SET filings · fetch_set")

            # Show workflow status (staged vs lake)
            st.info("""
            **2-Phase Workflow:**
            1️⃣ **Fetch** → Downloads & stages data to `D:\\.AI\\mydata_bot\\data\\staging\\<TICKER>\\`
            2️⃣ **Copy to lake** → Copies NEW files to `D:\\data_lake\\TH\\<TICKER>\\` (happens automatically)
            3️⃣ **NLM Sync** → Update NotebookLM with new data via NLM_Update tool

            After fetch completes, check readiness to see what's staged vs in lake.
            """)
            st.write("Statements (SEC FS, FS2, FS3), MD&A, One Report, Oppday slides + transcripts, JUMP+ and factsheets "
                     "into the lake. Runs in the background; one run at a time. The lake is copy-only: existing lake files "
                     "are never replaced.")

            fs_scope = st.segmented_control("Stocks", ["Single", "Multiple", "Holdlist", "Watchlist"],
                                            default="Single", key="fs_scope")
            fs_tickers = []
            if fs_scope == "Single":
                fs_tickers = [t.strip().upper() for t in st.text_input("Ticker", placeholder="VIH", key="fs_one").split(",")
                              if t.strip()][:1]
            elif fs_scope == "Multiple":
                fs_tickers = [t.strip().upper() for t in
                              st.text_input("Tickers, separated by ','", placeholder="VIH,BCH,CHG", key="fs_many")
                              .replace(" ", ",").split(",") if t.strip()]
            elif fs_scope:
                bl = blacklist()
                fs_tickers = [t for t in read_list(fs_scope.lower()) if t not in bl]
                st.caption(f"{len(fs_tickers)} stocks in {fs_scope.lower()} (blacklist removed)")

            fs_mode = st.segmented_control(
                "Mode", ["Quarter", "Quick update", "Full history", "Factsheets only", "Rebuild md (offline)"],
                default="Quarter", key="fs_mode",
                help="Quarter = one quarter merged into the existing files (--period). Quick = SEC FS, Oppday, transcripts, "
                     "JUMP+ and factsheets for the last N days. Full = everything. Rebuild md = no download.")
            fs_args = []
            if fs_mode == "Quarter":
                with st.container(horizontal=True, vertical_alignment="bottom"):
                    be_now = date.today().year + 543
                    year = st.number_input("Year (B.E.)", min_value=2550, max_value=be_now + 1, value=be_now, key="fs_year")
                    quarter = st.segmented_control("Quarter", ["Q1", "Q2", "Q3", "Q4", "Latest"], default="Latest",
                                                   key="fs_quarter")
                extras = st.pills("Also fetch", ["One Report", "Transcripts", "JUMP+"], selection_mode="multi", key="fs_with")
                fs_args += ["--period", "latest" if quarter in (None, "Latest") else f"{int(year)}{quarter}"]
                fs_args += [{"One Report": "--with-reports", "Transcripts": "--with-transcripts",
                             "JUMP+": "--with-jump-plus"}[e] for e in extras or []]
            elif fs_mode == "Quick update":
                fs_args += ["--quick", "--quick-days", int(st.number_input("Days back", 7, 730, 90, key="fs_qdays"))]
            elif fs_mode == "Factsheets only":
                fs_args += ["--factsheets-only"]
            elif fs_mode == "Rebuild md (offline)":
                if st.toggle("OCR scanned PDFs (slow)", key="fs_ocr"):
                    fs_args += ["--ocr"]

            with st.container(horizontal=True, vertical_alignment="bottom"):
                overwrite = st.toggle("Overwrite existing files", key="fs_overwrite",
                                      help="Refetch factsheets and transcripts already in staging. Lake files are never replaced.")
                to_lake = st.toggle("Publish to lake", value=True, key="fs_lake", help="Off = fetch into staging only (--no-lake).")
                lake_dry = st.toggle("Lake dry run", key="fs_lake_dry", disabled=not to_lake,
                                     help="Print the lake file names that would be created; copy nothing.")
                headful = st.toggle("Show browser", key="fs_headful")
            fs_args += (["--overwrite"] if overwrite else []) + ([] if to_lake else ["--no-lake"]) + \
                (["--lake-dry-run"] if to_lake and lake_dry else []) + (["--headful"] if headful else [])
            nlm_choice = st.segmented_control(
                "After fetch: NotebookLM", ["Off", "Ask", "Auto"], default="Ask", key="fs_nlm", disabled=not to_lake,
                help="Ask = the readiness card shows what is new, you press Update. Auto = new filings / transcripts are "
                     "staged and uploaded to the stock's notebook at the end of the fetch (sources are added, never deleted).")
            if to_lake and nlm_choice and nlm_choice != "Ask":
                fs_args += ["--nlm", nlm_choice.lower()]

            with st.expander("Advanced: skip steps, history depth"):
                skip_map = {"SEC FS": "--skip-fs", "FS2": "--skip-fs2", "FS3": "--skip-fs3", "MD&A": "--skip-mda",
                            "One Report": "--skip-reports", "Oppday": "--skip-oppday", "Transcripts": "--skip-transcripts",
                            "JUMP+": "--skip-jump-plus", "SET factsheet": "--skip-set-factsheet", "Jitta": "--skip-jitta"}
                skips = st.pills("Click to :orange-background[**Skip**]", list(skip_map), selection_mode="multi",
                                 key="fs_skips")
                st.caption("Click to skip: for steps you don't need this run, e.g. JUMP+ and factsheets when you "
                           "only want the new quarter.")
                with st.container(horizontal=True, vertical_alignment="bottom"):
                    fs_periods = st.number_input("SEC FS quarters", 1, 60, 20, key="fs_fsp")
                    mda_years = st.number_input("MD&A years", 1, 10, 5, key="fs_mday")
                    opp_years = st.number_input("Oppday years (0 = all)", 0, 20, 0, key="fs_oppy")
                    limit = st.number_input("Max transcripts (0 = no limit)", 0, 500, 0, key="fs_limit")
                mda_lang = st.segmented_control("MD&A language", ["th", "en", "both"], default="both", key="fs_mdalang")
            fs_args += [skip_map[s] for s in skips or []]
            fs_args += (["--fs-periods", int(fs_periods)] if fs_periods != 20 else []) + \
                (["--mda-years", int(mda_years)] if mda_years != 5 else []) + \
                (["--oppday-years", int(opp_years)] if opp_years else []) + (["--limit", int(limit)] if limit else []) + \
                (["--mda-lang", mda_lang] if mda_lang and mda_lang != "both" else [])

            fs_full = ([",".join(fs_tickers)] if fs_tickers else []) + fs_args + ["--actor", "MANUAL_DASHBOARD"]
            st.code("python -X utf8 scripts\\fetch_set.py " + " ".join(shlex.quote(str(a)) for a in fs_full),
                    language="bash")

            fs_pid = fs.running_pid()
            fu_pid = fetch_update_ui.fu.running_pid()
            if fu_pid and not fs_pid:
                st.info(f"fetch_update is running (PID {fu_pid}); start fetch_set after it ends.",
                        icon=":material/hourglass:")
            with st.container(horizontal=True):
                fs_start = st.button("Start fetch_set", type="primary", icon=":material/cloud_download:", key="fs_start",
                                     disabled=bool(fs_pid) or bool(fu_pid) or not fs_tickers)
                fs_stop = st.button("Stop after current stock", icon=":material/stop_circle:", key="fs_stop",
                                    disabled=not fs_pid)
            if fs_start:
                new_pid, _ = du.start_background("fetch_set.py", *fs_full, log_prefix="fetch_set")
                with st.spinner("Starting…"):
                    for _ in range(20):          # wait (max 10 s) until the run holds its lock, so progress auto-refreshes
                        if fs.running_pid() or not du.pid_alive(new_pid):
                            break
                        time.sleep(0.5)
                st.toast(f"fetch_set started (PID {new_pid})", icon=":material/rocket_launch:")
                st.rerun()
            if fs_stop:
                ok, out = du.run_script("fetch_set.py", "--stop", "--actor", "MANUAL_DASHBOARD", timeout=60)
                st.toast(out.splitlines()[-1] if out else "stop requested", icon=":material/stop_circle:")

            @st.fragment(run_every="5s" if fs_pid else None)
            def fetch_set_run_panel():
                pid = fs.running_pid()
                log = du.newest_log("fetch_set")
                if not log:
                    st.caption("No fetch_set run from the dashboard yet.")
                    return
                p = du.fetch_set_progress(log)
                total = p["total"] or 1
                done = p["done"] if pid else (total if not p["end"] else p["done"])
                with st.container(horizontal=True):
                    st.metric("Run", "Running" if pid else "Finished", border=True)
                    st.metric("Stocks done", f"{done} / {p['total'] or '1'}", border=True)
                    st.metric("Now on", (p["current"] or "-") if pid else "-", border=True)
                if not pid and p["end"]:
                    st.warning(p["end"], icon=":material/warning:")
                st.caption(f"Log: `{log}`")
                st.code(du.tail(log, 20) or "(empty)", language="text")
                if not pid:
                    readiness_ui.card(p["tickers"], key="rd_fs")

            fetch_set_run_panel()

        with st.container(border=True):
            st.subheader("SET news")
            st.write("Incremental: fetches from the last mark; duplicates are skipped by SET news id.")
            days = st.number_input("Or force a window of N days (0 = incremental)", min_value=0, max_value=60, value=0)
            if st.button("Fetch SET news", type="primary", icon=":material/cloud_download:"):
                args = ["--actor", "MANUAL_DASHBOARD"] + (["--days", str(int(days))] if days else [])
                with st.spinner("Contacting SET…"):
                    ok, out = du.run_script("set_news.py", *args)
                line = next((l for l in reversed(out.splitlines()) if l.startswith("[")), out[-200:])
                (st.success if ok and line.startswith("[SUCCESS]") else st.error)(line, title="Receipt")
                st.code(out, language="text")

    with sub_upd:
        fetch_update_ui.render()   # scripts/fetch_update.py

    with sub_sync:
        fetch_sync_ui.render()     # scripts/fetch_sync.py (replaces the sidebar Quick update)


with tab_broker:
    sub_brk, sub_tisco = st.tabs([":material/article: fetch_broker", ":material/account_balance_wallet: Tisco"],
                                 key="fetch_broker_sub")
    with sub_tisco:
        tisco_ui.render()   # fetch_broker --step tisco
    with sub_brk:
        with st.container(border=True):
            st.subheader("Broker papers")
            st.write("fetch_broker: research emails (Outlook, Gmail), Settrade consensus + broker portals, sector papers, "
                     "reading cards, and broker_research.md. Runs weekdays 12:30 by itself (task \"MyData fetch_broker\").")
            steps = st.pills("Steps", ["email", "consensus", "sector", "pack", "export"], selection_mode="multi",
                             default=["consensus", "pack", "export"], key="broker_steps")
            scope = st.segmented_control("Stocks", ["Queue", "Choose"], default="Queue", key="broker_scope")
            picked = st.multiselect("Tickers", sorted(set(du.tickers_in_lake()) | set(queue())), key="broker_tickers") \
                if scope == "Choose" else []
            with st.container(horizontal=True, vertical_alignment="bottom"):
                since = st.number_input("Papers from the last N days", min_value=0, max_value=365, value=30, key="broker_since")
                no_gmail = st.toggle("Skip Gmail", value=True, key="broker_no_gmail",
                                     help="Keep on until GMAIL_USER and GMAIL_APP_PASSWORD are in mydata_bot\\.env.")
                dry = st.toggle("Dry run", value=False, key="broker_dry", help="Show what would be fetched; write nothing.")
            if "email" in (steps or []) and not dry:
                st.caption(":material/info: Email moves each processed email to Trash / Deleted Items, but only after all its "
                           "papers are safely in the lake.")
            if st.button("Run fetch_broker", type="primary", icon=":material/cloud_download:", key="broker_run",
                         disabled=not steps or (scope == "Choose" and not picked)):
                args = ["--step", *steps, "--since-days", int(since), "--actor", "MANUAL_DASHBOARD"]
                args += (["--ticker", *picked] if picked else []) + (["--no-gmail"] if no_gmail else []) + (["--dry-run"] if dry else [])
                with st.spinner("Fetching broker papers (polite: 1.5 s between requests)…"):
                    ok, out = du.run_script("fetch_broker.py", *args, timeout=3 * 3600)
                receipts = [l for l in out.splitlines() if l.startswith("[")]
                bad = [l for l in receipts if not l.startswith("[SUCCESS]")]
                (st.success if ok and not bad else st.error)("\n\n".join(receipts[-12:]) or out[-300:], title="Receipts")
                with st.expander("Full output"):
                    st.code(out[-20000:], language="text")
                if not dry and picked:
                    st.session_state["broker_ready"] = list(picked)
                    # Auto-trigger readiness check after fetch
                    st.info("✅ Fetch complete! Check **Readiness** below to verify data in lake.")
            if st.session_state.get("broker_ready"):
                @st.fragment
                def broker_readiness():
                    readiness_ui.card(st.session_state["broker_ready"], key="rd_br")
                broker_readiness()

with tab_thaivi:
    with st.container(border=True):
        import fetch_thaivi as tv
        import thaivi_db as tdb
        from common import read_list

        st.subheader("ThaiVI ร้อยคนร้อยหุ้น")
        st.write("fetch_thaivi: posts, likes and author levels into data\\thaivi.db; new posts to the lake as "
                 "`new-posts.md`, the full set once a month. A stock's first fetch reads the latest 50 pages; "
                 "later runs carry on from the last saved page. Runs in the background; one run at a time.")
        lists = {"Holdlist": read_list("holdlist"), "Watchlist": read_list("watchlist"), "All-list": tv.read_all_list()}
        scope = st.segmented_control("Stocks", ["Single", "Multiple", "Holdlist", "Watchlist", "All-list"],
                                     default="Single", key="tv_scope")
        tickers = []
        if scope == "Single":
            tickers = tdb.split_tickers(st.text_input("Ticker", placeholder="BH", key="tv_one"))[:1]
        elif scope == "Multiple":
            tickers = tdb.split_tickers(st.text_input("Tickers, separated by ','", placeholder="BH,CPALL,VIH", key="tv_many"))
        elif scope:
            bl = tv.blacklist()
            tickers = [t for t in lists[scope] if t not in bl]
            st.caption(f"{len(tickers)} stocks in {scope.lower()} (blacklist removed)"
                       + (". A first pass over all-list takes a day or more (1.5 s per page)." if scope == "All-list" else ""))
        unknown = tv.unknown_tickers(tickers) if scope in ("Single", "Multiple") else []
        if unknown:
            st.warning(f"Not in all-list-TH.txt: {', '.join(unknown)}. Check the spelling.", icon=":material/help:")

        with st.container(horizontal=True, vertical_alignment="bottom"):
            pages = st.segmented_control("Pages", ["Auto", "Whole thread"], default="Auto", key="tv_pages",
                                         help="Auto = latest 50 pages on a stock's first fetch, then carry on from the last saved page.")
            cache_only = st.toggle("Cache only", value=False, key="tv_nolake", help="Database and cache only; nothing written to the lake.")
            dry = st.toggle("Dry run", value=False, key="tv_dry", help="List the stocks that would be fetched; fetch nothing.")

        pid, run, items = du.thaivi_progress()
        args = {"Holdlist": ["--holdlist"], "Watchlist": ["--watchlist"], "All-list": ["--alllist"]}.get(scope) or \
            ([",".join(tickers)] if tickers else [])
        args += (["--all"] if pages == "Whole thread" else []) + (["--no-lake"] if cache_only else []) + \
            (["--dry-run"] if dry else []) + ["--actor", "MANUAL_DASHBOARD"]
        with st.container(horizontal=True):
            start = st.button("Dry run" if dry else "Start fetch", type="primary", icon=":material/cloud_download:",
                              key="tv_start", disabled=bool(pid) or not tickers)
            stop = st.button("Stop after current stock", icon=":material/stop_circle:", key="tv_stop", disabled=not pid)
        if start and dry:
            ok, out = du.run_script("fetch_thaivi.py", *args, timeout=120)
            st.code(out[-5000:], language="text")
        elif start:
            new_pid, log = du.start_background("fetch_thaivi.py", *args, log_prefix="thaivi")
            with st.spinner("Starting…"):
                import time
                for _ in range(20):          # wait (max 10 s) until the run holds its lock, so progress auto-refreshes
                    if tv.running_pid() or not du.pid_alive(new_pid):
                        break
                    time.sleep(0.5)
            st.toast(f"ThaiVI fetch started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()
        if stop:
            ok, out = du.run_script("fetch_thaivi.py", "--stop", "--actor", "MANUAL_DASHBOARD", timeout=60)
            st.toast(out.splitlines()[-1] if out else "stop requested", icon=":material/stop_circle:")

        @st.fragment(run_every="5s" if pid else None)
        def thaivi_run_panel():
            pid, run, items = du.thaivi_progress()
            if not run:
                st.caption("No ThaiVI run yet.")
                return
            done = [i for i in items if i["status"] != "RUNNING"]
            current = next((i["ticker"] for i in items if i["status"] == "RUNNING"), None)
            state = "Running" if pid else run["status"].title()
            with st.container(horizontal=True):
                st.metric("Run", f"{state}", border=True)
                st.metric("Stocks done", f"{len(done)} / {run['total']}", border=True)
                st.metric("New posts", sum(i["new_posts"] or 0 for i in done), border=True)
                st.metric("New 👑 L1-2 / 💎 L3", f"{sum(i['new_l1'] or 0 for i in done)} / {sum(i['new_l3'] or 0 for i in done)}",
                          border=True)
            st.caption(f"Run {run['run_id']} · {run['mode']} · started {run['started']}"
                       + (f" · now on **{current}**" if pid and current else "")
                       + (f" · finished {run['finished']}" if run.get("finished") else "")
                       + (f" · {run['note']}" if run.get("note") else ""))
            if done:
                st.dataframe(
                    [{"stock": i["ticker"], "status": i["status"], "new posts": i["new_posts"], "👑 new": i["new_l1"],
                      "💎 new": i["new_l3"], "posts": i["posts"], "pages downloaded": i["pages_fetched"],
                      "lake files": i["lake_files"], "note": i["note"]} for i in reversed(done)],
                    hide_index=True, alt="ThaiVI results per stock for the latest run")
            log = du.newest_log("thaivi")
            if log:
                st.caption(f"Log: `{log}`")
                st.code(du.tail(log, 15) or "(empty)", language="text")
            if not pid and done:
                readiness_ui.card([i["ticker"] for i in done], key="rd_tv")

        thaivi_run_panel()

with tab_new:
    with st.container(border=True):
        import new_stock as ns

        st.subheader("New stock / Update stock")
        st.write("One run for a stock: fetch_set (full history) → ThaiVI → broker papers (backfill, consensus, pack, export) → "
                 "rebuild index → NotebookLM → readiness. A failed step does not stop the next ones. Runs in the background; one run at a time.")

        with st.container(horizontal=True, vertical_alignment="bottom"):
            ns_mode = st.segmented_control("Mode", ["New stock", "Update stock"], default="New stock", key="ns_mode",
                                          help="New = lake does not have this stock yet. Update = stock exists; fetch new data (copy-only).")
            ns_t = st.text_input("Ticker", placeholder="BH", key="ns_ticker").strip().upper()

        with st.container(horizontal=True, vertical_alignment="bottom"):
            ns_list = st.segmented_control("Add to list", ["Watchlist", "Holdlist", "None"], default="Watchlist",
                                           key="ns_list")
            ns_nlm = st.segmented_control("NotebookLM", ["Off", "Ask", "Auto"], default="Ask", key="ns_nlm",
                                          help="Ask = preview only; update from the readiness card. Auto = create / "
                                               "update the notebook at the end.")
        if ns_t:
            from fetch_thaivi import blacklist as _bl, unknown_tickers as _unknown
            if ns_t in _bl():
                st.error(f"{ns_t} is on the blacklist; new_stock will refuse it.", icon=":material/block:")
            elif _unknown([ns_t]):
                st.warning(f"{ns_t} is not in all-list-TH.txt. Check the spelling.", icon=":material/help:")
            elif du.ticker_dir_exists(ns_t):
                if ns_mode == "New stock":
                    st.warning(f"{ns_t} already has a lake folder. Switch to 'Update stock' mode to fetch new data.",
                              icon=":material/warning:")
                else:
                    st.info(f"{ns_t} update: fetches new data (copy-only, nothing replaced).", icon=":material/info:")
            elif ns_mode == "Update stock":
                st.warning(f"{ns_t} not in lake yet. Switch to 'New stock' mode.", icon=":material/warning:")

        ns_mode_arg = "new" if ns_mode == "New stock" else "update"
        ns_args = [ns_t, "--mode", ns_mode_arg, "--list", (ns_list or "None").lower(), "--nlm", (ns_nlm or "Ask").lower(),
                   "--actor", "MANUAL_DASHBOARD"]
        st.code("python -X utf8 scripts\\new_stock.py " + " ".join(ns_args), language="bash")
        ns_pid = ns.running_pid()
        # Validate mode vs folder existence
        folder_exists = du.ticker_dir_exists(ns_t) if ns_t else False
        ns_mode_ok = (ns_mode == "New stock" and not folder_exists) or (ns_mode == "Update stock" and folder_exists)

        with st.container(horizontal=True):
            ns_start = st.button(f"Start {ns_mode.lower()}", type="primary", icon=":material/rocket_launch:",
                                key="ns_start", disabled=bool(ns_pid) or not ns_t or not ns_mode_ok)
            ns_stop = st.button("Stop after current step", icon=":material/stop_circle:", key="ns_stop",
                                disabled=not ns_pid)
        if ns_start:
            new_pid, _ = du.start_background("new_stock.py", *ns_args, log_prefix="new_stock")
            with st.spinner("Starting…"):
                for _ in range(20):
                    if ns.running_pid() or not du.pid_alive(new_pid):
                        break
                    time.sleep(0.5)
            st.toast(f"new stock {ns_t} started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()
        if ns_stop:
            ok, out = du.run_script("new_stock.py", "--stop", "--actor", "MANUAL_DASHBOARD", timeout=60)
            st.toast(out.splitlines()[-1] if out else "stop requested", icon=":material/stop_circle:")

        @st.fragment(run_every="5s" if ns_pid else None)
        def new_stock_panel():
            pid = ns.running_pid()
            log = du.newest_log("new_stock")
            if not log:
                st.caption("No new stock / update stock run yet.")
                return
            p = du.new_stock_progress(log)
            icons = {"OK": "✅", "FAILED": "❌", "BUSY": "⏳ busy", "SKIPPED": "➖", "RUNNING": "🔄"}
            with st.container(horizontal=True):
                st.metric("Run", "Running" if pid else "Finished", border=True)
                st.metric("Stock", p["ticker"] or "-", border=True)
                st.metric("Steps done", f"{sum(s[2] != 'RUNNING' for s in p['steps'])} / {p['total']}", border=True)
            if p["steps"]:
                st.dataframe([{"step": n, "name": name, "status": f"{icons.get(s, '')} {s}"} for n, name, s in p["steps"]],
                             hide_index=True, alt="Steps of the stock run and their status")
            if not pid and p["end"]:
                (st.success if p["end"].startswith("[done]") and "FAILED" not in p["end"] and "BUSY" not in p["end"]
                 else st.warning)(p["end"])
            st.caption(f"Log: `{log}`")
            st.code(du.tail(log, 20) or "(empty)", language="text")
            if not pid and p["ticker"]:
                readiness_ui.card([p["ticker"]], key="rd_ns")

        new_stock_panel()

with tab_tools:
    tool_mig, tool_irw, tool_nlm, tool_web, tool_ocr = st.tabs([":material/drive_file_move: Migration Raw",
                                                                 ":material/language: Fetch_IR_web",
                                                                 ":material/cloud_upload: NLM_Update",
                                                                 ":material/public: Fetch_Web",
                                                                 ":material/document_scanner: OCR"], key="tools_tab")
    with tool_mig:
        migration_ui.render()      # scripts/migrate_thstock.py
    with tool_irw:
        ir_web_ui.render()         # scripts/fetch_ir_web.py
    with tool_nlm:
        nlm_ui.render()            # scripts/nlm_update.py
    with tool_web:
        fetch_web_ui.render()      # scripts/fetch_web.py
    with tool_ocr:
        ocr_ui.render()            # scripts/ocr_lake.py
