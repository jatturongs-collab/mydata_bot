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

st.divider()
st.subheader("Remove a stock")
st.caption("Takes one stock out of the bot completely: lake folder, staging and IR cache are MOVED to "
           "`etc/_removed/<T>_<time>/` (nothing deleted), its registry rows are saved there and cleared, and it is "
           "taken off the holdlist / watchlist. The NotebookLM notebook is not touched. Use this instead of deleting "
           "a lake folder by hand.")
import remove_stock  # noqa: E402

with st.container(border=True):
    rm_t = st.text_input("Ticker to remove", key="rm_ticker", placeholder="e.g. TRT").strip().upper()
    if rm_t:
        p = remove_stock.plan(rm_t)
        rows = [{"what": f"move {k}", "where": str(path), "files": n} for k, path, n in p["folders"]]
        rows.append({"what": "clear registry", "where": "data\registry.db",
                     "files": p["registry_items"] + p["watermarks"]})
        rows += [{"what": f"remove from {name}", "where": f"config/{name}.txt", "files": n}
                 for name, n in p["lists"].items()]
        st.dataframe(rows, hide_index=True, alt=f"What removing {rm_t} would change")
        if not p["folders"] and not p["registry_items"] and not p["watermarks"] and not p["lists"]:
            st.info(f"The bot has nothing for {rm_t}.", title="Nothing to remove")
        else:
            confirm = st.text_input(f"Type {rm_t} again to confirm", key="rm_confirm")
            if st.button(f"Remove {rm_t}", icon=":material/delete:", type="primary",
                         disabled=confirm.strip().upper() != rm_t, key="rm_go"):
                dest = remove_stock.apply(rm_t, actor="MANUAL_DASHBOARD")
                st.success(f"Moved to {dest}. Delete its NotebookLM notebook yourself if you no longer need it.",
                           title=f"{rm_t} removed")
