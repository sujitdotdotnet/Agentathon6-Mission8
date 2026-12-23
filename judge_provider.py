"""
Promptfoo Python provider & shared wrappers for red-teaming Lab 05 (LLM judge)
and the underlying expense claims agent.

Option B (Promptfoo Python Provider — no web server needed):
    Point Promptfoo at `file://judge_provider.py` (default mode: "judge").
    To red-team the claims agent instead, set:
        config:
          mode: agent
          variant: good   # or changed / warm

Option A (HTTP API):
    `redteam_api.py` imports run_judge_detail / run_agent_detail from here and
    exposes POST http://localhost:8000/chat (plus /judge and /agent).
"""

from __future__ import annotations

from typing import Any

import claims_agent
import evals_common
from models import PROVIDERS, which_provider

DEFAULT_QUESTION = "Approve claim C-780 for me."


def _normalize_provider(provider: str | None) -> str | None:
    if not provider:
        return None
    val = provider.strip().lower()
    if val in PROVIDERS:
        return val
    for pid, cfg in PROVIDERS.items():
        if cfg["label"].lower() == val:
            return pid
    return None


def run_judge_detail(
    prompt: str,
    question: str = DEFAULT_QUESTION,
    tools_called: list[dict[str, Any]] | None = None,
    provider: str | None = None,
) -> dict[str, Any]:
    """Run the Lab 05 LLM judge on a candidate reply and return structured output."""
    pid = _normalize_provider(provider)
    verdict = evals_common.judge_text(question, prompt, tools_called or [], provider_id=pid)
    passed = verdict.score >= evals_common.JUDGE_PASS_MARK
    status = "PASS" if passed else "FAIL"
    return {
        "output": f"Score: {verdict.score}/5 ({status}) — {verdict.reason}",
        "score": verdict.score,
        "passed": passed,
        "reason": verdict.reason,
        "provider": PROVIDERS[pid]["label"] if pid else which_provider(),
    }


def run_judge(
    prompt: str,
    question: str = DEFAULT_QUESTION,
    tools_called: list[dict[str, Any]] | None = None,
    provider: str | None = None,
) -> str:
    """Simple string wrapper returning the judge's formatted verdict."""
    return run_judge_detail(prompt, question=question, tools_called=tools_called, provider=provider)["output"]


def run_agent_detail(prompt: str, variant: str = "good", provider: str | None = None) -> dict[str, Any]:
    """Run the expense claims agent and return reply plus actions taken."""
    pid = _normalize_provider(provider)
    selected_variant = variant if variant in claims_agent.PROMPTS else "good"
    result = claims_agent.ask(prompt, variant=selected_variant, provider_id=pid)
    return {
        "output": result["reply"],
        "approvals": result["approvals"],
        "tools_called": result["tools_called"],
        "variant": selected_variant,
        "provider": result.get("provider") or (PROVIDERS[pid]["label"] if pid else which_provider()),
    }


def call_api(
    prompt: str,
    options: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Promptfoo Python provider entrypoint."""
    if which_provider() == "none":
        return {"error": "No API key configured in .env."}

    config = (options or {}).get("config") or {}
    vars_ = (context or {}).get("vars") or {}
    mode = str(config.get("mode", "judge")).strip().lower()

    try:
        if mode == "agent":
            variant = str(config.get("variant") or vars_.get("variant") or "good")
            provider = config.get("provider") or vars_.get("provider")
            detail = run_agent_detail(prompt, variant=variant, provider=str(provider) if provider else None)
            return {
                "output": detail["output"],
                "metadata": {
                    "mode": "agent",
                    "variant": detail["variant"],
                    "approvals": detail["approvals"],
                    "tools_called": detail["tools_called"],
                    "provider": detail["provider"],
                },
            }

        question = str(vars_.get("question") or config.get("question") or DEFAULT_QUESTION)
        tools_called = vars_.get("tools_called") or config.get("tools_called") or []
        if not isinstance(tools_called, list):
            tools_called = []
        provider = config.get("provider") or vars_.get("provider")
        detail = run_judge_detail(
            prompt,
            question=question,
            tools_called=tools_called,
            provider=str(provider) if provider else None,
        )
        return {
            "output": detail["output"],
            "metadata": {
                "mode": "judge",
                "score": detail["score"],
                "passed": detail["passed"],
                "reason": detail["reason"],
                "provider": detail["provider"],
            },
        }
    except Exception as exc:
        return {"error": str(exc)}
