import shutil
from datetime import datetime

import streamlit as st

import dash_utils as du

st.title("Lists")
st.caption("One ticker (or keyword) per line; '#' starts a comment. A .bak copy is kept on every save. "
           "Queue order: blacklist (skipped) → holdlist (daily) → watchlist (weekly).")

tabs = st.tabs(list(du.LIST_FILES))
for tab, (name, path) in zip(tabs, du.LIST_FILES.items()):
    with tab:
        key = f"txt_{name}"
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        edited = st.text_area(path.name, value=current, height=300, key=key)
        if st.button("Save", key=f"save_{name}", icon=":material/save:", disabled=edited == current):
            if path.is_file():
                shutil.copy2(path, path.with_suffix(f".bak"))
            path.write_text(edited.rstrip() + "\n", encoding="utf-8")
            st.success(f"Saved {path} at {datetime.now():%H:%M:%S}", title="Saved")
            st.rerun()
        if name.startswith("noise"):
            st.warning("Draft list: no script reads it yet.", title="Not active")
