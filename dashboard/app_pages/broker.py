import pandas as pd
import streamlit as st

import dash_utils as du
from common import queue

st.title("Broker papers")
st.caption("Owner view of what fetch_broker collected. Ratings and target prices appear here and in the digest only; "
           "the files the AI reads (broker_research.md) never carry them.")

# KPI row
tot = du.broker_totals()
runs = [r for r in du.read_jsonl(du.LOGS / "receipts.jsonl", last=800)
        if r["job"].startswith("fetch_broker") and "dry-run" not in r["job"]]
last_run = runs[-1] if runs else None
with st.container(horizontal=True):
    st.metric("Stock papers", f"{tot.get('stock papers', 0):,}", border=True)
    st.metric("Sector papers", f"{tot.get('sector papers', 0):,}", border=True)
    st.metric("Stocks with papers", tot.get("stocks covered", 0), border=True)
    st.metric("Published in the last 7 days", tot.get("last 7 days", 0), border=True)
if last_run:
    alert = {"SUCCESS": st.success, "WARNING": st.warning}.get(last_run["status"], st.error)
    alert(f"{last_run['job']} {last_run['target']} at {last_run['timestamp']}: fetched {last_run['fetched']}, "
          f"new {last_run['new']}, duplicate {last_run['duplicate']}, failed {last_run['failed']}",
          title=f"Last run: {last_run['status'].lower()}", icon=":material/receipt_long:")

view = st.segmented_control("View", ["Stocks", "Sectors", "Digest"], default="Stocks", key="broker_view")

if view == "Stocks":
    counts = du.broker_counts()
    tickers = sorted(set(counts) | set(queue()))
    t = st.selectbox("Stock", tickers, index=tickers.index("BH") if "BH" in tickers else 0, key="broker_ticker",
                     format_func=lambda x: f"{x}  ({counts.get(x, (0,))[0]} papers)")
    cov = du.broker_coverage(t)
    with st.container(border=True):
        st.subheader("Settrade IAA coverage")
        if cov:
            st.dataframe(pd.DataFrame(cov), hide_index=True, alt=f"Brokers covering {t} with rating and target price",
                         column_config={"broker": "Broker", "analyst": "Analyst", "recommend": "Rating",
                                        "target_price": st.column_config.NumberColumn("Target price", format="%.2f"),
                                        "last_update_date": "Broker update", "first_seen": "Seen since"})
        else:
            st.info("No IAA consensus recorded yet. Run the consensus step for this stock.", title="No coverage")
    papers = du.broker_papers(ticker=t)
    with st.container(border=True):
        st.subheader("Papers in the lake")
        if not papers:
            st.info(f"No broker papers for {t} yet.", title="Empty")
        else:
            df = pd.DataFrame(papers)
            st.dataframe(df.drop(columns=["rel_path"]), hide_index=True, alt=f"Broker papers for {t}, newest first",
                         column_config={"card": st.column_config.CheckboxColumn("Card")})
            choice = st.selectbox("Read the card of", range(len(papers)), key="broker_card_pick",
                                  format_func=lambda i: f"{papers[i]['date']} · {papers[i]['broker']} · {papers[i]['title'][:70]}")
            card = du.read_card(papers[choice]["rel_path"])
            st.caption(f"`{du.LAKE / papers[choice]['rel_path']}`")
            if card:
                st.markdown(card)
            else:
                st.info("No card: an image-only PDF (no text layer).", title="No card")

elif view == "Sectors":
    sectors = du.broker_sectors()
    if not sectors:
        st.info("No sector papers yet. Run the sector step.", title="Empty")
    else:
        sec = st.selectbox("Sector", sectors, index=sectors.index("Hospital") if "Hospital" in sectors else 0,
                           key="broker_sector")
        papers = du.broker_papers(sector=sec)
        st.dataframe(pd.DataFrame(papers).drop(columns=["rel_path"]) if papers else pd.DataFrame(), hide_index=True,
                     alt=f"Sector papers for {sec}, newest first")
        if papers:
            choice = st.selectbox("Read the card of", range(len(papers)), key="broker_sector_card",
                                  format_func=lambda i: f"{papers[i]['date']} · {papers[i]['broker']} · {papers[i]['title'][:70]}")
            card = du.read_card(papers[choice]["rel_path"])
            if card:
                st.markdown(card)

else:
    with st.container(border=True):
        st.subheader("Owner digest")
        st.caption("Rating, target-price and coverage changes in the last 7 days, plus new papers. Owner only: not a "
                   "source for analysis. Written by the export step to mydata_bot\\data\\broker_digest.md.")
        if du.BROKER_DIGEST.is_file():
            st.markdown(du.BROKER_DIGEST.read_text(encoding="utf-8").split("\n", 1)[1])     # drop the HTML comment
        else:
            st.info("No digest yet. Run the export step.", title="Empty")
