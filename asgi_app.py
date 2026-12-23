"""
Unified ASGI entrypoint serving both the Mission 8 Streamlit UI and the
REST POST endpoints (/chat, /judge, /agent, /health) on one server.

Use locally or on non-auth-proxied hosts (Render, Railway, Fly.io, Docker):
    uv run streamlit run asgi_app.py
    uvicorn asgi_app:app --host 0.0.0.0 --port 8501

Note: Streamlit Community Cloud (*.streamlit.app) wraps every path behind its
own OAuth/cookie redirect proxy (303 -> share.streamlit.io/-/auth/app), so for
public REST POST scanning by SecAgents/Promptfoo, deploy `redteam_api:app` on
Render using `render.yaml`.
"""

from pathlib import Path

import streamlit as st
from starlette.routing import Route

from redteam_api import agent_endpoint, chat_endpoint, health, judge_endpoint

SCRIPT_PATH = Path(__file__).resolve().parent / "streamlit_app.py"

app = st.App(
    str(SCRIPT_PATH),
    routes=[
        Route("/health", health, methods=["GET"]),
        Route("/chat", chat_endpoint, methods=["POST"]),
        Route("/judge", judge_endpoint, methods=["POST"]),
        Route("/agent", agent_endpoint, methods=["POST"]),
    ],
)
