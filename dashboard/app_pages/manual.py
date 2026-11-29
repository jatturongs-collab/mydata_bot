"""Manual: read the manuals in doc\\ inside the dashboard (same files as doc\\index.html, list from build_docs.DOCS)."""
import re

import streamlit as st

import dash_utils  # noqa: F401  (puts scripts\ on sys.path)
import build_docs

DOC = build_docs.DOC
DOCS = [(f, t, d) for f, t, d in build_docs.DOCS if (DOC / f).is_file()]
TITLE = {f: t for f, t, _d in DOCS}

st.title("Manual")
st.caption(f"คู่มือการดึงข้อมูลเข้าคลัง · ไฟล์อยู่ที่ `{DOC}` · เปิดในเบราว์เซอร์: `{DOC / 'index.html'}`")

pick = st.selectbox("คู่มือ", [f for f, _t, _d in DOCS], format_func=TITLE.get, key="manual_pick")
if pick:
    desc = next(d for f, _t, d in DOCS if f == pick)
    st.caption(f"{desc} · `{pick}`")
    md = (DOC / pick).read_text(encoding="utf-8")
    # links to other manuals: show the manual's name (pick it from the list above)
    md = re.sub(r"\[([^\]]+)\]\(([A-Za-z0-9_\-]+\.md)\)",
                lambda m: f"**{TITLE.get(m.group(2), m.group(1))}**", md)
    with st.container(border=True):
        st.markdown(md)
