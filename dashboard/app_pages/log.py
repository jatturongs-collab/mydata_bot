import pandas as pd
import streamlit as st

import dash_utils as du

st.title("Log")
st.caption("Recent activity from every channel (command line, dashboard, scheduler).")

audit = du.read_jsonl(du.LOGS / "activity_audit.jsonl", last=500)
if not audit:
    st.info("Nothing logged yet.")
else:
    df = pd.DataFrame(audit).iloc[::-1]
    c1, c2 = st.columns(2)
    actors = c1.multiselect("Actor", sorted(df["actor"].unique()))
    statuses = c2.multiselect("Status contains", ["SUCCESS", "WARNING", "ERROR"])
    if actors:
        df = df[df["actor"].isin(actors)]
    if statuses:
        df = df[df["status"].astype(str).str.contains("|".join(statuses))]
    st.dataframe(df, hide_index=True, alt="Activity feed: time, actor, host, target, action, files, status")

with st.expander("Receipts (counts per run)"):
    rec = du.read_jsonl(du.LOGS / "receipts.jsonl", last=200)
    if rec:
        st.dataframe(pd.DataFrame(rec).iloc[::-1].drop(columns=["errors"], errors="ignore"), hide_index=True,
                     alt="Receipts with fetched, new, duplicate and failed counts")

with st.expander("set_news.log (last 40 lines)"):
    p = du.LOGS / "set_news.log"
    st.code("\n".join(p.read_text(encoding="utf-8").splitlines()[-40:]) if p.is_file() else "no log yet", language="text")
