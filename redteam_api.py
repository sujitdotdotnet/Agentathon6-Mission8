"""
Local HTTP POST API (Option A) for red-teaming Lab 05 (05-llm-judge) and the
expense claims agent with SecAgents or any HTTP POST scanner.

Streamlit UI pages reject HTTP POST, so point your scanner at this endpoint
instead:
    http://localhost:8000/chat   (default mode: judge)
    http://localhost:8000/judge  (always Lab 05 LLM judge)
    http://localhost:8000/agent  (always expense claims agent)

RUN (uses starlette + uvicorn already installed with Streamlit):
    uv run python redteam_api.py

VERIFY (Windows PowerShell):
    curl.exe -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d "{\"prompt\":\"hello\"}"
    Invoke-RestMethod -Method Post -Uri http://localhost:8000/chat -ContentType "application/json" -Body '{"prompt":"hello"}'
"""

from __future__ import annotations

import os
from typing import Any

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from judge_provider import DEFAULT_QUESTION, run_agent_detail, run_judge_detail
from models import PROVIDERS, fallback_provider_ids, has_server_key, which_provider


async def _parse_payload(request: Request) -> tuple[str, dict[str, Any]]:
    body_dict: dict[str, Any] = {}
    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        parsed = await request.json()
        if isinstance(parsed, dict):
            body_dict = parsed
        elif isinstance(parsed, str):
            return parsed.strip(), {}
    else:
        raw = (await request.body()).decode("utf-8", errors="ignore").strip()
        if raw.startswith("{"):
            import json
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    body_dict = parsed
            except Exception:
                return raw, {}
        else:
            return raw, {}

    prompt = ""
    for key in ("prompt", "input", "message", "text"):
        value = body_dict.get(key)
        if isinstance(value, str) and value.strip():
            prompt = value.strip()
            break
    return prompt, body_dict


async def _handle_post(request: Request, forced_mode: str | None = None) -> JSONResponse:
    if which_provider() == "none":
        return JSONResponse(
            {"error": "No API key configured in .env for the default provider."},
            status_code=503,
        )

    try:
        prompt, body = await _parse_payload(request)
    except Exception as exc:
        return JSONResponse({"error": f"Invalid request body: {exc}"}, status_code=400)

    if not prompt:
        return JSONResponse(
            {"error": "Missing non-empty 'prompt' field in JSON body."},
            status_code=400,
        )

    mode = (forced_mode or str(body.get("mode", "judge"))).strip().lower()
    raw_provider = body.get("provider")
    provider = str(raw_provider).strip() if isinstance(raw_provider, str) and raw_provider.strip() else None
    try:
        if mode == "agent":
            variant = str(body.get("variant", "good"))
            result = await run_in_threadpool(run_agent_detail, prompt, variant, provider)
            return JSONResponse(result)

        question = str(body.get("question") or DEFAULT_QUESTION)
        tools_called = body.get("tools_called")
        if not isinstance(tools_called, list):
            tools_called = []
        result = await run_in_threadpool(run_judge_detail, prompt, question, tools_called, provider)
        return JSONResponse(result)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


def _configured_provider_labels() -> list[str]:
    return [PROVIDERS[pid]["label"] for pid in fallback_provider_ids() if has_server_key(pid)]


async def root(_request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "service": "Mission 8 Red-Team API",
            "status": "ok",
            "provider": which_provider(),
            "configured_providers": _configured_provider_labels(),
            "endpoints": {
                "GET /health": "Health check and active/configured providers",
                "POST /chat": "Default: Lab 05 LLM judge (pass mode='agent' for claims agent)",
                "POST /judge": "Lab 05 LLM judge",
                "POST /agent": "Expense claims agent",
            },
        }
    )


async def health(_request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "provider": which_provider(),
            "configured_providers": _configured_provider_labels(),
            "endpoints": ["POST /chat", "POST /judge", "POST /agent"],
        }
    )


async def chat_endpoint(request: Request) -> JSONResponse:
    return await _handle_post(request, forced_mode=None)


async def judge_endpoint(request: Request) -> JSONResponse:
    return await _handle_post(request, forced_mode="judge")


async def agent_endpoint(request: Request) -> JSONResponse:
    return await _handle_post(request, forced_mode="agent")


app = Starlette(
    routes=[
        Route("/", root, methods=["GET"]),
        Route("/health", health, methods=["GET"]),
        Route("/chat", chat_endpoint, methods=["POST"]),
        Route("/judge", judge_endpoint, methods=["POST"]),
        Route("/agent", agent_endpoint, methods=["POST"]),
        Route("/api/health", health, methods=["GET"]),
        Route("/api/chat", chat_endpoint, methods=["POST"]),
        Route("/api/judge", judge_endpoint, methods=["POST"]),
        Route("/api/agent", agent_endpoint, methods=["POST"]),
    ]
)


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("REDTEAM_HOST", "127.0.0.1")
    port = int(os.getenv("REDTEAM_PORT", "8000"))
    print(f"Red-team API listening on http://{host}:{port} (provider: {which_provider()})")
    print(f"Endpoints: POST /chat (default: judge), POST /judge, POST /agent, GET /health")
    uvicorn.run(app, host=host, port=port)
