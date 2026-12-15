"""Settings for Ask Foresight's language model, read from environment variables.

The assistant talks to any OpenAI-compatible chat endpoint. That covers:
  * Groq (hosted open models, free tier):  https://api.groq.com/openai/v1
  * Ollama running locally:                http://localhost:11434/v1
  * vLLM, LM Studio, OpenRouter and similar servers.
Set FORESIGHT_AI_PROVIDER=none to run Foresight with no language model at all.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

FALLBACKS = {"groq": "openai/gpt-oss-20b"}

PRESETS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),

    "ollama": ("http://localhost:11434/v1", "qwen2.5:7b-instruct"),
}


@dataclass(frozen=True)
class AISettings:
    provider: str = "openai_compatible"  # "openai_compatible" or "none"
    base_url: str = PRESETS["groq"][0]
    model: str = PRESETS["groq"][1]
    api_key: str | None = None
    timeout_s: float = 30.0
    max_tool_rounds: int = 6
    temperature: float = 0.4
    max_history_messages: int = 30
    # used when the main model is rate-limited (Groq's free tier allows a few thousand tokens a minute per model)
    fallback_model: str | None = None
    # gpt-oss models think before answering; "low" keeps that short, which is faster and uses fewer tokens
    reasoning_effort: str | None = None
    # how long to wait for a rate limit to clear before falling back, in seconds
    max_retry_wait_s: float = 8.0
    # the most time one answer may take, every model call, wait and tool included. Hosted on Vercel a request is
    # stopped after 60 seconds (maxDuration in vercel.json), so this stays well under it: when the budget runs out
    # the assistant gives its built-in answer instead of the request being cut off with no answer at all.
    turn_budget_s: float = 40.0

    @property
    def configured(self) -> bool:
        if self.provider == "none":
            return False
        # Hosted endpoints need a key; local servers such as Ollama do not.
        local = self.base_url.startswith(("http://localhost", "http://127.0.0.1", "http://ollama", "http://host.docker.internal"))
        return bool(self.api_key) or local

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "AISettings":
        e = os.environ if env is None else env
        preset = e.get("FORESIGHT_AI_PRESET", "").lower()
        base, model = PRESETS.get(preset, (cls.base_url, cls.model))
        base = e.get("FORESIGHT_AI_BASE_URL", base).rstrip("/")
        # Go by the address, not the preset: with only an API key set, Foresight uses Groq and needs its backup model too.
        backup = FALLBACKS["groq"] if base == PRESETS["groq"][0] else ""
        return cls(
            provider=e.get("FORESIGHT_AI_PROVIDER", "openai_compatible").lower(),
            base_url=base,
            model=e.get("FORESIGHT_AI_MODEL", model),
            api_key=e.get("FORESIGHT_AI_API_KEY") or None,
            timeout_s=float(e.get("FORESIGHT_AI_TIMEOUT", "30")),
            max_tool_rounds=int(e.get("FORESIGHT_AI_MAX_TOOL_ROUNDS", "6")),
            temperature=float(e.get("FORESIGHT_AI_TEMPERATURE", "0.4")),
            fallback_model=e.get("FORESIGHT_AI_FALLBACK_MODEL", backup) or None,
            reasoning_effort=e.get("FORESIGHT_AI_REASONING_EFFORT", "low") or None,
            turn_budget_s=float(e.get("FORESIGHT_AI_TURN_BUDGET", "40")),
        )
