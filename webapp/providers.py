"""AI providers a client can pick in the dashboard, with suggested models."""

from __future__ import annotations

import logging
import re
import threading
import time

from tradingagents.llm_clients.api_key_env import get_api_key_env
from tradingagents.llm_clients.model_catalog import get_model_options

log = logging.getLogger(__name__)

PROVIDERS: dict[str, str] = {
    "openrouter": "OpenRouter (one key, hundreds of models)",
    "openai": "OpenAI (GPT)",
    "anthropic": "Anthropic (Claude)",
    "google": "Google (Gemini)",
    "deepseek": "DeepSeek",
    "xai": "xAI (Grok)",
    "mistral": "Mistral",
}

# Providers whose models are listed live rather than from the shared catalog.
# The client must name the models; we only suggest.
LIVE_LISTED = {"openrouter"}

_MODEL_ID = re.compile(r"^[A-Za-z0-9._:/\-]{1,100}$")

# OpenRouter vendors whose newest models make sensible suggestions (the same
# shortlist the CLI uses); anything else can still be typed in.
_OPENROUTER_MAINSTREAM = {
    "openai", "anthropic", "google", "deepseek", "qwen", "mistralai",
    "meta-llama", "x-ai", "z-ai", "minimax", "moonshotai",
}
_OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
_CACHE_SECONDS = 12 * 3600
_RETRY_SECONDS = 600
_cache: dict[str, tuple[float, list[tuple[str, str]]]] = {}
_cache_lock = threading.Lock()


def _fetch_openrouter_models() -> list[tuple[str, str]]:
    """OpenRouter's public model list as (label, model id), newest mainstream first."""
    import requests

    resp = requests.get(_OPENROUTER_MODELS_URL, timeout=5)
    resp.raise_for_status()
    models = resp.json().get("data", [])
    models.sort(key=lambda m: m.get("created") or 0, reverse=True)
    pairs = [(m.get("name") or m["id"], m["id"]) for m in models if m.get("id")]
    mainstream = [
        (name, mid) for name, mid in pairs
        if not mid.startswith("~") and mid.split("/", 1)[0] in _OPENROUTER_MAINSTREAM
    ]
    return [(label, mid) for label, mid in (mainstream or pairs)[:25] if _MODEL_ID.fullmatch(mid)]


def openrouter_models(fetch=_fetch_openrouter_models) -> list[tuple[str, str]]:
    """Cached suggestions; an empty list when OpenRouter cannot be reached."""
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get("openrouter")
        if cached and cached[0] > now:
            return cached[1]
    try:
        models = fetch()
        ttl = _CACHE_SECONDS
    except Exception as exc:  # noqa: BLE001 - suggestions are optional
        log.warning("Could not fetch OpenRouter models: %s", exc)
        models, ttl = [], _RETRY_SECONDS
    with _cache_lock:
        _cache["openrouter"] = (now + ttl, models)
    return models


def model_choices(provider: str, mode: str) -> list[tuple[str, str]]:
    """(label, model id) suggestions for a provider; may touch the network for OpenRouter."""
    if provider == "openrouter":
        return openrouter_models()
    try:
        options = get_model_options(provider, mode)
    except KeyError:
        return []
    return [(label, value) for label, value in options if value != "custom"]


def default_model(provider: str, mode: str) -> str:
    """A safe default model, or '' when the client must choose (OpenRouter)."""
    if provider in LIVE_LISTED:
        return ""
    choices = model_choices(provider, mode)
    return choices[0][1] if choices else ""


def api_key_env(provider: str) -> str:
    env = get_api_key_env(provider)
    if provider not in PROVIDERS or not env:
        raise ValueError(f"unsupported provider: {provider!r}")
    return env


def valid_model_id(value: str) -> bool:
    return bool(_MODEL_ID.fullmatch(value))
