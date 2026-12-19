"""AI providers a client can pick in the dashboard, with suggested models."""

from __future__ import annotations

import re

from tradingagents.llm_clients.api_key_env import get_api_key_env
from tradingagents.llm_clients.model_catalog import get_model_options

PROVIDERS: dict[str, str] = {
    "openai": "OpenAI (GPT)",
    "anthropic": "Anthropic (Claude)",
    "google": "Google (Gemini)",
    "deepseek": "DeepSeek",
    "xai": "xAI (Grok)",
    "mistral": "Mistral",
}

_MODEL_ID = re.compile(r"^[A-Za-z0-9._:/\-]{1,100}$")


def model_choices(provider: str, mode: str) -> list[tuple[str, str]]:
    """(label, model id) pairs from the shared catalog, without the custom entry."""
    return [(label, value) for label, value in get_model_options(provider, mode) if value != "custom"]


def default_model(provider: str, mode: str) -> str:
    choices = model_choices(provider, mode)
    return choices[0][1] if choices else ""


def api_key_env(provider: str) -> str:
    env = get_api_key_env(provider)
    if provider not in PROVIDERS or not env:
        raise ValueError(f"unsupported provider: {provider!r}")
    return env


def valid_model_id(value: str) -> bool:
    return bool(_MODEL_ID.fullmatch(value))
