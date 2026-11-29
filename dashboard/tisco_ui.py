"""Fetch > fetch_broker > Tisco: Tisco e-Research papers -> stocks of a chosen list; the rest to the archive on G:.
Downloads are recorded in data/tisco.db (tisco_db.py), so a paper is never downloaded twice."""
import pandas as pd
import streamlit as st

import dash_utils as du
import fetch_broker as FB
import tisco_db as TD

SCOPE_LABEL = {"stock": "Individual stock", "holdlist": "Holdlist", "watchlist": "Watchlist", "alllist": "All-list"}
TOTAL_ON_TISCO = 9100          # Company Report list, 1820 pages x 5 (2026-11-21)


@st.cache_data(ttl=60, show_spinner=False)
def _items(scope, tickers):
    return FB.tisco_items(scope=scope, tickers=list(tickers))


def _save_prefs():
    ss = st.session_state
    TD.save_prefs(mode=(ss.get("tisco_mode") or "Ask").lower(),
                  scope={v: k for k, v in SCOPE_LABEL.items()}.get(ss.get("tisco_scope"), "holdlist"),
                  tickers=ss.get("tisco_tickers") or [])
    _items.clear()


def render():
    p = TD.prefs()
    with st.container(border=True):
        st.subheader("Tisco research")
        st.write("Tisco e-Research needs your sign-in. Sign in inside Claude's browser pane and ask Claude to download; "
                 "every paper is recorded in `data\\tisco.db`, so nothing is downloaded twice. **Distribute** files the "
                 "papers of the chosen stocks into their `references\\` (name, text twin and reading card as for every "
                 f"broker paper), then moves every PDF out of the local inbox `{TD.INBOX}` to the archive "
                 f"`{TD.ARCHIVE}` to save disk. Widen the list later and the archived papers are filed from there.")

        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.segmented_control("Distribute to", list(SCOPE_LABEL.values()), default=SCOPE_LABEL[p["scope"]],
                                 key="tisco_scope", on_change=_save_prefs)
            st.segmented_control("After download", ["Ask", "Auto"], default=p["mode"].capitalize(), key="tisco_mode",
                                 on_change=_save_prefs,
                                 help="Auto = the receiver distributes by itself every 50 new papers and at the end "
                                      "of a download run. Ask = nothing happens until you press Distribute.")
        scope = {v: k for k, v in SCOPE_LABEL.items()}.get(st.session_state.get("tisco_scope"), p["scope"])
        if scope == "stock":
            st.multiselect("Stocks", sorted(set(du.tickers_in_lake())), default=[t for t in p["tickers"]],
                           key="tisco_tickers", on_change=_save_prefs, accept_new_options=True)
        tickers = tuple(st.session_state.get("tisco_tickers") or p["tickers"]) if scope == "stock" else ()

        items = _items(scope, tickers)
        if not items:
            st.info("No Tisco paper recorded yet.", icon=":material/inbox:")
            return
        df = pd.DataFrame(items)
        waiting = df[df.in_scope & df.on_disk & ~df.filed]
        local = df[df.location == "inbox"]
        with st.container(horizontal=True):
            st.metric("Downloaded", f"{len(df):,} / {TOTAL_ON_TISCO:,}", border=True)
            st.metric("Filed in lake", int(df.filed.sum()), border=True)
            st.metric("To file for this list", len(waiting), border=True)
            st.metric("Local inbox", len(local), border=True)
            st.metric("Archive on G:", int((df.location == "archive").sum()), border=True)

        with st.container(horizontal=True, vertical_alignment="bottom"):
            dry = st.toggle("Dry run", value=False, key="tisco_dry", help="Show what would happen; write and move nothing.")
            run = st.button("Distribute", type="primary", icon=":material/move_to_inbox:", key="tisco_run",
                            disabled=waiting.empty and local.empty or (scope == "stock" and not tickers))
        if run:
            args = ["--step", "tisco", "export", "--actor", "MANUAL_DASHBOARD", "--tisco-scope", scope]
            args += (["--ticker", *tickers] if scope == "stock" else []) + (["--dry-run"] if dry else [])
            with st.spinner(f"Filing {len(waiting)} paper(s), moving {len(local)} PDF(s) to the archive…"):
                ok, out = du.run_script("fetch_broker.py", *args, timeout=3 * 3600)
            receipts = [l for l in out.splitlines() if l.startswith("[") and "tisco" in l]
            bad = [l for l in receipts if not l.startswith("[SUCCESS]")]
            (st.success if ok and not bad else st.error)("\n\n".join(receipts[-12:]) or out[-300:], title="Receipts")
            with st.expander("Full output"):
                st.code(out[-20000:], language="text")
            _items.clear()

        show = st.segmented_control("Show", ["To file", "Filed", "Other stocks", "All"], default="To file",
                                    key="tisco_show")
        view = {"To file": waiting, "Filed": df[df.filed], "Other stocks": df[~df.in_scope]}.get(show, df)
        st.dataframe(view[["date", "ticker", "title", "filed", "in_scope", "location", "saved_as"]], hide_index=True,
                     alt=f"Tisco papers: {(show or 'all').lower()}",
                     column_config={"filed": st.column_config.CheckboxColumn("Filed"),
                                    "in_scope": st.column_config.CheckboxColumn("In list"),
                                    "location": st.column_config.TextColumn("PDF in"),
                                    "saved_as": st.column_config.TextColumn("File")})
