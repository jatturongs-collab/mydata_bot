import pandas as pd
import streamlit as st

import dash_utils as du
from common import queue

st.title("Status")
st.caption("What is in the data lake, how fresh it is, and whether the last runs worked.")

# last run of every job
rows = du.read_jsonl(du.LOGS / "receipts.jsonl", last=500)
last = {}
for r in rows:
    last[(r["job"], r["target"])] = r
st.subheader("Last run of each job")
if last:
    icons = {"SUCCESS": "🟢", "WARNING": "🟡", "ERROR": "🔴"}
    st.dataframe(
        pd.DataFrame([{"": icons.get(r["status"], "⚪"), "job": r["job"], "target": r["target"], "when": r["timestamp"],
                       "fetched": r["fetched"], "new": r["new"], "duplicate": r["duplicate"], "failed": r["failed"]}
                      for r in last.values()]).sort_values("when", ascending=False),
        hide_index=True, alt="Last receipt of every job with status light and counts")
else:
    st.info("No job has run yet.", title="No receipts")

# freshness per ticker
st.subheader("Stocks")
tick = sorted(set(du.tickers_in_lake()) | set(queue()))
news = du.news_counts(tick, days=7)


@st.cache_data(ttl=300, show_spinner=False)
def _ready(ticker, stamp):            # stamp = newest lake change, so a fetch refreshes the lights at once
    import readiness
    return readiness.summary(ticker)



broker = du.broker_counts()
table = []
for t in tick:
    s = du.stock_status(t)
    r = _ready(t, du.lake_stamp(t))
    s = {"ticker": s.pop("ticker"), "raw": r["raw"], "index": r["index"], "NotebookLM": r["notebooklm"], **s}
    n = news.get(t)
    s["news 7d"] = n[0] if n else 0
    s["latest news"] = n[1] if n else "-"
    b = broker.get(t)
    s["broker papers"] = b[0] if b else 0
    s["newest broker paper"] = (b[1] or "-") if b else "-"
    table.append(s)
if table:
    st.dataframe(pd.DataFrame(table), hide_index=True, alt="Per-stock freshness of filings, transcripts, references and news")
    st.caption("raw / index / NotebookLM: 🟢 ready · 🟡 behind or to do · 🔵 waiting for your Update NotebookLM (not an error) · 🔴 problem · "
               "⚪ not applicable. "
               "Details and fix buttons on the Readiness page.")
    missing = [s["ticker"] for s in table if not s["folder"] and s["tier"] != "-"]
    if missing:
        st.warning(f"No data-lake folder yet for: {', '.join(missing)}", title="Listed but empty")
else:
    st.info("No stock folders yet.")

with st.expander("Files waiting for your decision"):
    nd = du.read_csv(du.common.MIGRATION_DIR / "needs_decision.csv")
    st.dataframe(pd.DataFrame(nd, columns=["ticker", "path", "why", "suggestion"][: len(nd[0])]) if nd else pd.DataFrame(),
                 hide_index=True, alt="Files the migration would not guess")
