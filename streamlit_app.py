"""
Mission 8: Evals and Observability - Multipage Streamlit Hub

Provides sidebar navigation and a Home overview linking to all labs 01 to 08.
Each lab file (01_*.py .. 08_*.py) also remains runnable standalone.

RUN:
    uv run streamlit run streamlit_app.py
"""

import os

import streamlit as st

from app_pages.catalog import LABS
from app_pages.sidebar import render_llm_sidebar

# On Streamlit Cloud there is no .env file. Keys are typed into the app's Secrets box.
try:
    for name in (
        "GROQ_API_KEY",
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "APP_PASSWORD",
    ):
        if name in st.secrets:
            os.environ[name] = st.secrets[name]
except Exception:
    pass   # running locally, where keys come from .env

st.set_page_config(layout="wide")

password = os.getenv("APP_PASSWORD", "")
if password != "" and not st.session_state.get("_app_authenticated", False):
    entered = st.text_input("Password", type="password", key="_app_password_input")
    if entered != password:
        st.stop()
    st.session_state["_app_authenticated"] = True

home_page = st.Page(
    "app_pages/home.py",
    title="Home",
    icon=":material/home:",
    url_path="home",
    default=True,
    help="Overview of Mission 8 with quick links to all labs from 01 to 08.",
)

lab_pages = [
    st.Page(
        lab["file"],
        title=lab["title"],
        icon=lab["icon"],
        url_path=lab["url_path"],
        help=lab["help"],
    )
    for lab in LABS
]

page = st.navigation(
    {
        "Overview": [home_page],
        "Labs (01 to 08)": lab_pages,
    },
    position="sidebar",
    expanded=True,
)
render_llm_sidebar()
page.run()
