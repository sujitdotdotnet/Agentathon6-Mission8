"""
models - One place that decides which model we talk to

Supports selecting a provider and optional per-session API key in the left
Streamlit sidebar (stored strictly in st.session_state, never in os.environ),
falling back to keys configured in .env / Streamlit Secrets.

  DEEPSEEK_API_KEY in .env   ->  DeepSeek answers (default when present)
  OPENROUTER_API_KEY in .env ->  OpenRouter answers
  GROQ_API_KEY in .env       ->  Groq answers
  OPENAI_API_KEY in .env     ->  OpenAI answers
  GEMINI_API_KEY in .env     ->  Google Gemini answers

You do not run this file. The labs import it.
"""

import hashlib
import os
import re
import sys
import tempfile
import time

from dotenv import load_dotenv

# override=True: the .env file in this folder always wins over keys saved in Windows settings.
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=True)

GROQ_MODEL = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"      # an open model, hosted by Groq
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"

PROVIDERS = {
    "deepseek": {
        "label": "DeepSeek",
        "model": DEEPSEEK_MODEL,
        "key_env": "DEEPSEEK_API_KEY",
        "key_hint": "sk-... (platform.deepseek.com)",
        "base_url": os.getenv("DEEPSEEK_BASE_URL") or None,
    },
    "openrouter": {
        "label": "OpenRouter",
        "model": os.getenv("OPENROUTER_MODEL") or "openrouter/free",
        "key_env": "OPENROUTER_API_KEY",
        "key_hint": "sk-or-... (openrouter.ai/keys)",
        "base_url": os.getenv("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1",
    },
    "groq": {
        "label": "Groq",
        "model": GROQ_MODEL,
        "key_env": "GROQ_API_KEY",
        "key_hint": "gsk_... (console.groq.com/keys)",
        "base_url": None,
    },
    "openai": {
        "label": "OpenAI",
        "model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
        "key_env": "OPENAI_API_KEY",
        "key_hint": "sk-... (platform.openai.com)",
        "base_url": os.getenv("OPENAI_BASE_URL") or None,
    },
    "gemini": {
        "label": "Google Gemini",
        "model": os.getenv("GEMINI_MODEL") or "gemini-2.5-flash",
        "key_env": "GEMINI_API_KEY",
        "key_hint": "AIza... (aistudio.google.com/api-keys)",
        "base_url": os.getenv("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai/",
    },
}

_DEFAULT_ORDER = ("deepseek", "openrouter", "groq", "openai", "gemini")
_PLACEHOLDER_KEY_RE = re.compile(
    r"^(?:your[_-]|sk-your|sk_your|gsk_your|aiza-your|replace[_-]|changeme|example|xxx+)",
    re.I,
)


def _configured_key(env_name):
    """Return a non-empty, non-placeholder API key from environment variables."""
    val = os.getenv(env_name, "").strip()
    if not val or _PLACEHOLDER_KEY_RE.match(val):
        return ""
    return val


def groq_key():
    return _configured_key("GROQ_API_KEY")


def deepseek_key():
    return _configured_key("DEEPSEEK_API_KEY")


def _marker_path():
    """Use /tmp on read-only serverless runtimes (e.g. Vercel), otherwise results/."""
    if os.getenv("VERCEL"):
        return os.path.join(tempfile.gettempdir(), ".mission8_groq_daily_limit")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", ".groq_daily_limit")


_MARKER = _marker_path()
_switched = [False]      # becomes True when shared Groq has run out for the day
if os.path.exists(_MARKER) and time.time() - os.path.getmtime(_MARKER) < 3 * 3600:
    _switched[0] = True   # an earlier step already found the limit; do not waste requests again


def _get_st_session_state():
    """Return Streamlit session_state only when running inside an active ScriptRunContext."""
    if "streamlit" not in sys.modules:
        return None
    try:
        try:
            from streamlit.runtime.scriptrunner import get_script_run_ctx
        except ImportError:
            from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
        if get_script_run_ctx() is None:
            return None
        import streamlit as st
        return st.session_state
    except Exception:
        return None


def has_server_key(provider_id):
    cfg = PROVIDERS.get(provider_id)
    if not cfg:
        return False
    return _configured_key(cfg["key_env"]) != ""


def default_provider_id():
    """Pick the first provider with a server key, respecting Groq daily-limit fallback."""
    for pid in _DEFAULT_ORDER:
        if pid == "groq" and _switched[0]:
            continue
        if has_server_key(pid):
            return pid
    return "deepseek"


def selected_provider_id():
    """Return the active provider ID (session sidebar choice, else server default)."""
    state = _get_st_session_state()
    if state is not None:
        pid = state.get("_llm_provider")
        if pid in PROVIDERS:
            return pid
    return default_provider_id()


def session_api_key():
    """Return the user-entered sidebar API key for the current session only."""
    state = _get_st_session_state()
    if state is None:
        return ""
    return str(state.get("_llm_api_key") or "").strip()


def active_api_key(provider_id=None):
    """Return the effective API key: session override first, then server env/secrets."""
    pid = provider_id or selected_provider_id()
    cfg = PROVIDERS.get(pid)
    if not cfg:
        return ""
    if pid == selected_provider_id():
        user_key = session_api_key()
        if user_key:
            return user_key
    return _configured_key(cfg["key_env"])


def active_model_fingerprint(provider_id=None):
    """Cache key distinguishing provider, model, and API key without exposing the key."""
    pid = provider_id or selected_provider_id()
    cfg = PROVIDERS[pid]
    key = active_api_key(pid)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12] if key else "none"
    return (pid, cfg["model"], digest)


def fallback_provider_ids(primary_pid=None):
    """Return ordered provider IDs to try: primary first, then other configured server keys."""
    primary = primary_pid or selected_provider_id()
    if primary not in PROVIDERS:
        primary = default_provider_id()

    # When a user pastes their own sidebar key without specifying provider_id,
    # respect that key instead of silently billing the shared server key.
    if primary_pid is None and session_api_key() != "":
        return [primary]

    candidates = []
    if active_api_key(primary):
        candidates.append(primary)
    for pid in _DEFAULT_ORDER:
        if pid in candidates:
            continue
        if pid == "groq" and _switched[0]:
            continue
        if has_server_key(pid):
            candidates.append(pid)
    return candidates or [primary]


_FALLBACK_ERROR_MARKERS = (
    "401",
    "402",
    "403",
    "429",
    "500",
    "502",
    "503",
    "504",
    "incorrect api key",
    "invalid api key",
    "authentication",
    "insufficient balance",
    "quota",
    "rate limit",
    "timeout",
    "overloaded",
    "service unavailable",
    "connection error",
)


def is_fallback_error(error):
    """True when an LLM error warrants falling back to the next configured provider."""
    text = str(error).lower()
    return any(marker in text for marker in _FALLBACK_ERROR_MARKERS)


def can_fall_back():
    """True only when using the shared Groq key and a shared DeepSeek key is available."""
    return (
        selected_provider_id() == "groq"
        and session_api_key() == ""
        and groq_key() != ""
        and deepseek_key() != ""
        and not _switched[0]
    )


def switch_to_deepseek():
    """Called when shared Groq says its daily limit is used up. From now on DeepSeek answers."""
    _switched[0] = True
    target = _marker_path()
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("groq daily limit reached")
    except OSError:
        fallback = os.path.join(tempfile.gettempdir(), ".mission8_groq_daily_limit")
        try:
            with open(fallback, "w", encoding="utf-8") as handle:
                handle.write("groq daily limit reached")
        except OSError:
            pass


def invoke_with_fallback(build, payload, **model_args):
    """Try each configured provider in order when a provider-level error occurs."""
    provider_id = model_args.pop("provider_id", None)
    candidates = fallback_provider_ids(provider_id)
    last_error = None
    for idx, pid in enumerate(candidates):
        try:
            return build(get_model(provider_id=pid, **model_args)).invoke(payload)
        except Exception as error:
            last_error = error
            if pid == "groq" and is_daily_limit_error(error) and deepseek_key() != "":
                switch_to_deepseek()
            if idx + 1 < len(candidates) and is_fallback_error(error):
                next_label = PROVIDERS[candidates[idx + 1]]["label"]
                print(f"  [{PROVIDERS[pid]['label']} failed. Falling back to {next_label}.]")
                continue
            raise
    if last_error is not None:
        raise last_error
    raise RuntimeError("No LLM provider API key configured.")


def is_daily_limit_error(error):
    text = str(error).lower()
    return "429" in text and ("per day" in text or "rpd" in text or "tpd" in text)


def which_provider():
    """Return the display name of the provider we will actually use, or 'none'."""
    state = _get_st_session_state()
    if state is not None and state.get("_llm_provider") in PROVIDERS:
        pid = state.get("_llm_provider")
        return PROVIDERS[pid]["label"] if active_api_key(pid) else "none"
    for pid in _DEFAULT_ORDER:
        if pid == "groq" and _switched[0]:
            continue
        if has_server_key(pid):
            return PROVIDERS[pid]["label"]
    return "none"


def get_model(temperature=0.0, max_tokens=500, provider_id=None):
    """Return a chat model for the requested/active provider and effective API key."""
    pid = provider_id or selected_provider_id()
    cfg = PROVIDERS[pid]
    key = active_api_key(pid)
    if not key:
        print(
            "No model key found for " + cfg["label"] + ". "
            "Paste your API key in the left sidebar or add " + cfg["key_env"] + " to .env."
        )
        raise SystemExit()

    if pid == "groq":
        from langchain_groq import ChatGroq
        # This model thinks before it answers, and the thinking counts towards max_tokens.
        # So we keep the thinking short and leave extra room, or the answer can come back empty.
        return ChatGroq(
            model=cfg["model"],
            api_key=key,
            temperature=temperature,
            max_tokens=max_tokens + 700,
            reasoning_effort="low",
            max_retries=8,
        )
    if pid == "deepseek":
        from langchain_deepseek import ChatDeepSeek
        kwargs = {}
        if cfg["base_url"]:
            kwargs["api_base"] = cfg["base_url"]
        return ChatDeepSeek(
            model=cfg["model"],
            api_key=key,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )

    from langchain_openai import ChatOpenAI
    kwargs = {}
    if cfg["base_url"]:
        kwargs["base_url"] = cfg["base_url"]
    return ChatOpenAI(
        model=cfg["model"],
        api_key=key,
        temperature=temperature,
        max_tokens=max_tokens,
        **kwargs,
    )
