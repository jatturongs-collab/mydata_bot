import streamlit as st

import dash_utils as du
import readiness
import readiness_ui
from common import read_list, queue

st.title("Readiness")
st.caption("Is a stock's data ready to use? Raw data in the lake, the index, and its NotebookLM notebook. "
           "Local checks only: nothing is fetched to show this page.")

scope = st.segmented_control("Stocks", ["One stock", "Holdlist", "Watchlist", "Queue"], default="One stock",
                             key="rd_scope")
if scope == "One stock":
    options = sorted(set(du.tickers_in_lake()) | set(queue()))
    T = st.selectbox("Stock", options, index=None, placeholder="Pick a stock", key="rd_one")
    if T:
        readiness_ui.detail(T, key="rd_page")
        exp = readiness.expected_quarter()
        st.caption(f"Filings are 🟢 when the newest FS / MD&A is Q{exp[1]}-{exp[0]} (the latest quarter whose filing "
                   "deadline has passed: quarter end + 45 days, Q4 + 60 days).")
elif scope:
    tickers = {"Holdlist": lambda: read_list("holdlist"), "Watchlist": lambda: read_list("watchlist"),
               "Queue": queue}[scope]()
    rows = []
    with st.spinner(f"Checking {len(tickers)} stocks…"):
        for T in tickers:
            checks = readiness.check(T)
            rows.append({"stock": T, **{r["check"]: r["light"] for r in checks},
                         "to do": ", ".join(dict.fromkeys(r["fix"] for r in checks if r["fix"]))})
    st.dataframe(rows, hide_index=True, alt=f"Readiness lights per check for every stock in the {scope.lower()}")
    st.caption("Pick “One stock” for the details and the fix buttons.")
