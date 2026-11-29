import json

import pandas as pd
import streamlit as st

import dash_utils  # noqa: F401  (puts scripts\ on sys.path)
import common
import news_status as N

# one colour per flag (Streamlit badges offer only 7 distinct colours, the board needs 9)
COLORS = {"News": "#2563eb", "FS": "#16a34a", "Opp": "#ea580c", "ThaiVI": "#9333ea", "Broker": "#dc2626",
          "Jump+": "#0891b2", "One": "#ca8a04", "IR": "#db2777", "Other": "#64748b"}
SHORT = {"News": "News", "FS": "FS", "Opp": "Opp", "ThaiVI": "TVI", "Broker": "Brk", "Jump+": "J+", "One": "One",
         "IR": "IR", "Other": "Oth"}
LISTS = {"Holdlist": "holdlist", "Watchlist": "watchlist", "Both": "queue"}


def chip(flag, n, short=True):
    label = SHORT[flag] if short else flag
    if n:
        style = f"background:{COLORS[flag]};color:#fff;border:1px solid {COLORS[flag]}"
        label += f" {n}" if n > 1 else ""
    else:
        style = "background:transparent;color:#9ca3af;border:1px solid rgba(156,163,175,.45)"
    return (f'<span style="{style};border-radius:4px;padding:0 4px;font-size:11px;line-height:17px;'
            f'white-space:nowrap">{label}</span>')


def chip_row(counts, short=True):
    inner = "".join(chip(f, counts.get(f, 0), short) for f in N.FLAGS)
    return f'<div style="display:flex;flex-wrap:wrap;gap:3px">{inner}</div>'


@st.cache_data(ttl=60, show_spinner=False)
def load_board(tickers):
    return N.flags_for(list(tickers))


def refresh():
    load_board.clear()


@st.dialog("What is new", width="large")
def details(t, flags):
    st.subheader(t)
    lit = [f for f in N.FLAGS if flags.get(f)]
    if not lit:
        st.info("Nothing new for this stock.", icon=":material/done_all:")
        return
    for f in lit:
        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center"):
                st.html(chip(f, len(flags[f]), short=False))
                if st.button(f"Mark {f} seen", key=f"seen_{t}_{f}", icon=":material/visibility:"):
                    N.mark_seen(t, f)
                    refresh()
                    st.rerun()
            df = pd.DataFrame(flags[f])[["when", "title", "path"]]
            st.dataframe(df, hide_index=True, alt=f"New {f} items for {t}",
                         column_config={"when": st.column_config.TextColumn("Arrived", width="small"),
                                        "title": st.column_config.TextColumn("Item", width="large"),
                                        "path": st.column_config.TextColumn("File / link")})
    if st.button("Mark everything seen", key=f"seen_{t}_all", type="primary", icon=":material/done_all:"):
        N.mark_seen(t)
        refresh()
        st.rerun()


st.title("News status")
st.caption("One card per stock. A coloured chip means something new arrived since you last marked it seen; "
           "grey means nothing new. Click a stock to see the items and mark them seen.")

with st.container(horizontal=True, vertical_alignment="bottom"):
    pick = st.segmented_control("List", list(LISTS), default="Holdlist", key="ns_list")
    only_new = st.toggle("Only stocks with something new", key="ns_only_new")
    if st.button("Refresh", icon=":material/refresh:"):
        refresh()

st.html(chip_row({f: 1 for f in N.FLAGS}, short=False))

last = common.DATA_DIR / "daily_run" / "last_run.json"
try:
    run = json.loads(last.read_text(encoding="utf-8"))
    ok = run.get("status") == "OK"
    (st.success if ok else st.warning)(
        f"{run.get('start', '?')[:16].replace('T', ' ')} - {run.get('end', '?')[11:16]}: {run.get('status')}. "
        f"New in that run: {run.get('new') or 'nothing'}",
        title="Last scheduled fetch", icon=":material/schedule:")
except Exception:
    st.info("No scheduled fetch has run yet (09:00 and 18:00).", title="Last scheduled fetch", icon=":material/schedule:")

lst = LISTS[pick or "Holdlist"]
tickers = common.queue() if lst == "queue" else common.read_list(lst)
board = load_board(tuple(tickers))
shown = [t for t in tickers if not only_new or any(board[t].values())]
n_new = sum(1 for t in tickers if any(board[t].values()))
st.caption(f"{n_new} of {len(tickers)} stocks have something new")

if not shown:
    st.info("Nothing new in this list.", icon=":material/done_all:")
with st.grid(10, gap="small", min_column_width=110):
    for t in shown:
        counts = {f: len(v) for f, v in board[t].items()}
        with st.container(border=True, gap="xsmall"):
            if st.button(t, key=f"card_{t}", width="stretch", type="primary" if any(counts.values()) else "secondary"):
                details(t, board[t])
            st.html(chip_row(counts))
