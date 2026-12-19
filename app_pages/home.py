"""Home overview page with direct links to all Mission 8 labs (01 to 08)."""

import streamlit as st

from app_pages.catalog import LABS
from models import which_provider

st.set_page_config(page_title="Mission 8: Evals and Observability", layout="wide")

st.title("Mission 8: Evals and Observability")
st.caption("All labs (01 to 08) in one place. Running on: " + which_provider())

if which_provider() == "none":
    st.warning(
        "No API key found. Put GROQ_API_KEY or DEEPSEEK_API_KEY in .env (local) "
        "or Secrets (cloud)."
    )

st.write(
    "Use the sidebar or the cards below to jump directly to any lab from 01 to 08. "
    "Each lab still works standalone with `uv run streamlit run <file>`."
)

for start in range(0, len(LABS), 2):
    cols = st.columns(2)
    for col, lab in zip(cols, LABS[start:start + 2]):
        with col:
            with st.container(border=True, height="stretch"):
                st.subheader(lab["title"])
                st.write(lab["help"])
                st.page_link(
                    lab["file"],
                    label="Open " + lab["title"],
                    icon=lab["icon"],
                    width="stretch",
                )
