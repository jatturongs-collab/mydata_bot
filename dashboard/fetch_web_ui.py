"""Fetch page -> Tools tab -> Fetch_Web: run scripts/fetch_web.py (report index page -> .html + .pdf + .md) from the dashboard."""
import shlex
import subprocess
import sys
import time
from pathlib import Path

import streamlit as st

import dash_utils as du
import fetch_web as fw

PREFIX = "fetch_web"
EXAMPLE_URL = "https://abcdfundth.com/insights"
EXAMPLE_DEST = r"D:\data_lake\HK\China_school"

_PICK = r"""
import sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
d = filedialog.askdirectory(title="Save Fetch_Web files into", initialdir=sys.argv[1] or None, mustexist=False)
print(d or "", end="")
"""


def pick_folder(start=""):
    """Native Windows 'browse for folder' dialog (the dashboard runs on this PC). -> path or ''."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"            # pythonw has no stdout to read the answer from
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        p = subprocess.run([str(exe), "-X", "utf8", "-c", _PICK, start or str(du.LAKE)], capture_output=True, text=True,
                           encoding="utf-8", timeout=600, creationflags=flags)
        return str(Path(p.stdout.strip())) if p.stdout.strip() else ""
    except Exception:
        return ""


def _browse():
    d = pick_folder(st.session_state.get("fw_dest", ""))
    if d:
        st.session_state["fw_dest"] = d


def _use_site(s):
    st.session_state["fw_url"], st.session_state["fw_dest"], st.session_state["fw_match"] = s["url"], s["dest"], s.get("match", "")


def render():
    st.session_state.setdefault("fw_url", "")
    st.session_state.setdefault("fw_dest", "")
    with st.container(border=True):
        st.subheader("Fetch_Web · fetch_web")
        st.write("Opens a page that lists reports (e.g. an *Insights* page), clicks each report link and saves it "
                 "three ways: the **.html** page, a printed **.pdf** and a **.md** text copy (tables kept). Names are "
                 "`YYYY-MM-DD_WEB_<name>`. Every saved report goes into `_fetch_web_index.csv` in the folder, so a "
                 "report already there is never downloaded twice. Nothing is overwritten.")

        sites = fw.load_sites()
        if sites:
            with st.expander(f"Recent pages · {len(sites)}", icon=":material/bookmarks:"):
                for i, s in enumerate(sites[:10]):
                    with st.container(horizontal=True, vertical_alignment="center"):
                        st.button("Use", key=f"fw_use_{i}", on_click=_use_site, args=(s,), icon=":material/input:")
                        st.caption(f"{s['url']} → `{s['dest']}`" + (f" · links with `{s['match']}`" if s.get("match") else "")
                                   + f" · last run {s.get('last_run', '')[:16].replace('T', ' ')}")

        url = st.text_input("IR page URL", key="fw_url", placeholder=EXAMPLE_URL,
                            help="The page that lists the reports. Each report link on it is opened and saved.").strip()
        with st.container(horizontal=True, vertical_alignment="bottom"):
            dest = st.text_input("Save to folder", key="fw_dest", placeholder=EXAMPLE_DEST,
                                 help="Must be inside the data lake, e.g. D:\\data_lake\\HK\\<name>. Created if missing.").strip()
            st.button("Browse…", icon=":material/folder_open:", key="fw_browse", on_click=_browse)
        dest_err = ""
        if dest:
            try:
                fw.check_dest(dest)
            except ValueError as e:
                dest_err = str(e)
                st.error(dest_err, icon=":material/block:")
            if not dest_err:
                rows = fw.read_index(dest)
                st.caption(f"{len(rows)} reports already indexed in this folder." if rows else "New folder / no index yet.")
        if url and not url.startswith("http"):
            st.warning("The URL must start with http:// or https://", icon=":material/warning:")

        with st.expander("Options"):
            with st.container(horizontal=True, vertical_alignment="bottom"):
                match = st.text_input("Only links containing (blank = auto)", key="fw_match", placeholder="/reports/",
                                      help="Auto takes same-site links at least three folders deep "
                                           "(like /reports/2026/11/<name>/), which skips menu pages.").strip()
                limit = st.number_input("Max new reports this run (0 = all)", 0, 500, 0, key="fw_limit")
                headful = st.toggle("Show browser", key="fw_headful")

        args = ["--url", url, "--dest", dest] + (["--match", match] if match else []) + \
            (["--limit", int(limit)] if limit else []) + (["--headful"] if headful else []) + ["--actor", "MANUAL_DASHBOARD"]
        st.code("python -X utf8 scripts\\fetch_web.py " + " ".join(shlex.quote(str(a)) for a in args), language="bash")

        pid = du.background_running(PREFIX)
        ready = url.startswith("http") and dest and not dest_err
        with st.container(horizontal=True):
            find = st.button("Find links", icon=":material/search:", key="fw_find", disabled=not ready or bool(pid),
                             help="Show which report links are new and which are already saved; download nothing.")
            start = st.button("Start download", type="primary", icon=":material/cloud_download:", key="fw_start",
                              disabled=not ready or bool(pid))
        if find:
            with st.spinner("Reading the page…"):
                ok, out = du.run_script("fetch_web.py", *args, "--list-only", timeout=300)
            st.code(out[-8000:], language="text")
        if start:
            new_pid, _ = du.start_background("fetch_web.py", *args, log_prefix=PREFIX)
            du.log_action(url, f"dashboard fetch_web -> {dest}", True)
            time.sleep(1)
            st.toast(f"fetch_web started (PID {new_pid})", icon=":material/rocket_launch:")
            st.rerun()

    @st.fragment(run_every="5s" if pid else None)
    def fetch_web_panel():
        running = du.background_running(PREFIX)
        log = du.newest_log(PREFIX)
        if log:
            with st.expander(f"Last dashboard run log · {'running' if running else 'finished'}", expanded=bool(running)):
                st.code(du.tail(log, 25) or "(empty)", language="text")
        else:
            st.caption("No Fetch_Web run yet.")
        d = st.session_state.get("fw_dest", "").strip()
        rows = fw.read_index(d) if d and Path(d).is_dir() else []
        if rows:
            st.subheader(f"Index · {Path(d).name}", divider="gray")
            st.dataframe([{k: r.get(k, "") for k in ("date", "title", "status", "md", "url", "fetched_at")}
                          for r in reversed(rows)], hide_index=True, width="stretch",
                         column_config={"url": st.column_config.LinkColumn("url")})
            st.caption(f"`{Path(d) / fw.INDEX_NAME}` · also logged to `data\\fetch_web\\index.jsonl`")

    fetch_web_panel()
