"""Shared left-sidebar controls for selecting an LLM provider and optional API key."""

import streamlit as st

from models import PROVIDERS, default_provider_id, has_server_key, session_api_key


def _on_provider_change() -> None:
    # Clear any user-pasted key when switching providers (matches QuizBuilderApp).
    st.session_state["_llm_api_key"] = ""


def render_llm_sidebar() -> None:
    """Render LLM provider selector and per-session API key input in the left sidebar."""
    if "_llm_provider" not in st.session_state or st.session_state["_llm_provider"] not in PROVIDERS:
        st.session_state["_llm_provider"] = default_provider_id()
    st.session_state.setdefault("_llm_api_key", "")

    with st.sidebar:
        st.divider()
        provider_id = st.selectbox(
            ":material/smart_toy: LLM Provider",
            options=list(PROVIDERS.keys()),
            format_func=lambda pid: PROVIDERS[pid]["label"],
            key="_llm_provider",
            persist_state="session",
            on_change=_on_provider_change,
            help="Choose which LLM provider runs the agent and judges in this session.",
        )

        cfg = PROVIDERS[provider_id]
        has_shared = has_server_key(provider_id)
        requirement = "Optional" if has_shared else "Required"
        key_title = f"{cfg['label']} API Key ({requirement})"

        st.caption(f"Model: `{cfg['model']}`")
        st.markdown(f"**:material/key: {key_title}**")
        if has_shared:
            st.markdown(
                ":orange[:material/lightbulb: Leave empty to use the shared key, or "
                "**PASTE YOUR OWN API KEY** to skip the shared rate limit and "
                "**GET RESPONSE FASTER**]"
            )
        else:
            st.markdown(
                f":orange[:material/lightbulb: Paste your {cfg['label']} API key. "
                "It is used for this session only and never stored.]"
            )

        st.text_input(
            key_title,
            type="password",
            placeholder=cfg["key_hint"],
            key="_llm_api_key",
            persist_state="session",
            label_visibility="collapsed",
        )

        if session_api_key():
            st.caption("Using your session API key (not saved to disk).")
        elif has_shared:
            st.caption("Using shared server key.")
        else:
            st.caption("No API key configured for this provider yet.")
