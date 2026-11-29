import json
from pathlib import Path

import streamlit as st

import alerts_ui


# YouTube page lives in the media zone (D:\.AI\media\ytsum); the root comes from config\config.json
_AI_ROOT = Path(json.loads((Path(__file__).resolve().parents[1] / "config" / "config.json").read_text(encoding="utf-8"))["ai_root"])

st.set_page_config(page_title="MyData control center", page_icon=":material/database:", layout="wide")

page = st.navigation([
    st.Page("app_pages/status.py", title="Status", icon=":material/monitoring:", default=True),
    st.Page("app_pages/news_status.py", title="News status", icon=":material/notifications:", url_path="news"),
    st.Page("app_pages/alert.py", title="Alert", icon=":material/notifications_active:", url_path="alert"),
    st.Page("app_pages/add.py", title="Add material", icon=":material/note_add:"),
    st.Page("app_pages/fetch.py", title="Fetch", icon=":material/cloud_download:"),
    st.Page("app_pages/readiness_page.py", title="Readiness", icon=":material/fact_check:", url_path="readiness"),
    st.Page("app_pages/broker.py", title="Broker papers", icon=":material/article:"),
    st.Page("app_pages/log.py", title="Log", icon=":material/history:"),
    st.Page("app_pages/lists.py", title="Lists", icon=":material/checklist:"),
    st.Page(_AI_ROOT / "media" / "ytsum" / "page_youtube.py", title="YouTube", icon=":material/smart_display:",
            url_path="youtube"),
    st.Page(_AI_ROOT / "my_project" / "portfolio-manager" / "dashboard" / "page_portfolio.py", title="Portfolio",
            icon=":material/account_balance_wallet:", url_path="portfolio"),
    st.Page("app_pages/manual.py", title="Manual", icon=":material/menu_book:", url_path="manual"),   # last = bottom
])
# the sidebar Quick update moved to Fetch -> fetch_set -> fetch_sync (2026-11-21)
with st.sidebar:
    alerts_ui.sidebar_bells()   # two price bells on every page (plays the alert sound)
page.run()
