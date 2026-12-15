"""Language-model providers.

Ask Foresight only needs one thing from a model: given the conversation and the
list of tools, either answer in text or ask for tool calls. Every provider here
implements that through `chat()`, so swapping Groq for Ollama is a settings change.
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .config import AISettings

log = logging.getLogger("foresight.assistant")


class ModelUnavailable(Exception):
    """The model could not be reached or refused the request. Shown honestly to the user."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str | None = None


@dataclass
class ModelTurn:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMProvider(Protocol):
    name: str
    model: str

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             deadline: float | None = None) -> ModelTurn:
        """`deadline` is a time.monotonic() value: the answer must be back by then, or ModelUnavailable."""
        ...


TOO_SLOW = "The language model took too long to answer."
# below this, a model call isn't worth starting: it would only be cut off
MIN_CALL_S = 2.0


class UnavailableProvider:
    """Used when no model is configured. Foresight still works; the assistant says so plainly."""

    name = "none"
    model = "none"

    def __init__(self, reason: str = "No language model is configured."):
        self.reason = reason

    def chat(self, messages, tools, deadline=None):
        raise ModelUnavailable(self.reason)


_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def _parse_arguments(raw: Any) -> tuple[dict[str, Any], str | None]:
    if isinstance(raw, dict):
        return raw, None
    if not raw:
        return {}, None
    try:
        val = json.loads(raw)
        return (val if isinstance(val, dict) else {"value": val}), None
    except (TypeError, json.JSONDecodeError):
        return {}, str(raw)


class OpenAICompatibleProvider:
    """Works with Groq, Ollama (/v1), vLLM, LM Studio, OpenRouter and similar servers."""

    name = "openai_compatible"

    _sleep = staticmethod(time.sleep)

    def __init__(self, settings: AISettings, client: httpx.Client | None = None):
        self.settings = settings
        self.model = settings.model
        self._client = client or httpx.Client(timeout=settings.timeout_s)

    def _time_left(self, deadline: float | None) -> float:
        """Seconds this call may take: the usual timeout, or less when the answer's time budget is nearly used up."""
        if deadline is None:
            return self.settings.timeout_s
        left = deadline - time.monotonic()
        if left < MIN_CALL_S:
            raise ModelUnavailable(TOO_SLOW)
        return min(self.settings.timeout_s, left)

    def _post(self, model: str, messages, tools, deadline: float | None = None) -> httpx.Response:
        timeout = self._time_left(deadline)
        payload: dict[str, Any] = {"model": model, "messages": messages, "temperature": self.settings.temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if self.settings.reasoning_effort and "gpt-oss" in model:
            payload["reasoning_effort"] = self.settings.reasoning_effort
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        url = f"{self.settings.base_url}/chat/completions"
        body = json.dumps(payload, separators=(",", ":"), default=str)
        try:
            return self._client.post(url, content=body, headers=headers, timeout=timeout)
        except httpx.TimeoutException as e:
            raise ModelUnavailable(TOO_SLOW) from e
        except httpx.HTTPError as e:
            raise ModelUnavailable(f"Could not reach the language model at {self.settings.base_url}.") from e

    @staticmethod
    def _retry_after(res: httpx.Response) -> float:
        try:
            return float(res.headers.get("retry-after", "2"))
        except ValueError:
            return 2.0

    def chat(self, messages, tools, deadline=None):
        res = self._post(self.model, messages, tools, deadline)
        if res.status_code == 429:
            # a short wait usually clears a per-minute limit; otherwise use the smaller model, which has its own limit.
            # Only wait if there is still time to ask again afterwards.
            wait = self._retry_after(res)
            room = float("inf") if deadline is None else deadline - time.monotonic() - MIN_CALL_S
            if wait <= min(self.settings.max_retry_wait_s, room):
                log.info("rate-limited; waiting %.1fs", wait)
                self._sleep(wait)
                res = self._post(self.model, messages, tools, deadline)
            if res.status_code == 429 and self.settings.fallback_model and self.settings.fallback_model != self.model:
                log.info("rate-limited; using %s for this step", self.settings.fallback_model)
                res = self._post(self.settings.fallback_model, messages, tools, deadline)
        if res.status_code == 429:
            raise ModelUnavailable("The language model's free-tier limit is used up for this minute. Wait about a minute and ask again.")
        if res.status_code in (401, 403):
            raise ModelUnavailable("The language model rejected the API key. Check FORESIGHT_AI_API_KEY.")
        if res.status_code >= 400:
            log.warning("model error %s: %s", res.status_code, res.text[:500])
            raise ModelUnavailable(f"The language model returned an error ({res.status_code}).")
        try:
            msg = res.json()["choices"][0]["message"]
        except (KeyError, IndexError, ValueError) as e:
            raise ModelUnavailable("The language model sent a reply Foresight couldn't read.") from e

        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args, bad = _parse_arguments(fn.get("arguments"))
            calls.append(ToolCall(id=tc.get("id") or f"call_{uuid.uuid4().hex[:8]}", name=fn.get("name", ""), arguments=args, raw_arguments=bad))
        content = msg.get("content")
        if not calls and content and tools:
            calls = self._calls_from_text(content, {t["function"]["name"] for t in tools})
            if calls:
                content = None
        return ModelTurn(content=content, tool_calls=calls)

    @staticmethod
    def _calls_from_text(text: str, names: set[str]) -> list[ToolCall]:
        """Small local models sometimes write the tool call as JSON text instead of using the
        tool-call field. Accept that, but only for tools we actually offered."""
        m = _JSON_BLOCK.search(text.strip())
        if not m:
            return []
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
        items = obj if isinstance(obj, list) else [obj]
        out = []
        for it in items:
            if not isinstance(it, dict):
                continue
            name = it.get("name") or (it.get("function") or {}).get("name")
            args = it.get("arguments", it.get("parameters", {}))
            if name in names:
                parsed, _ = _parse_arguments(args)
                out.append(ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name=name, arguments=parsed))
        return out


def build_provider(settings: AISettings) -> LLMProvider:
    if not settings.configured:
        return UnavailableProvider("No language model is connected. An admin can connect one by adding a Groq API key (or an Ollama address) to the server's .env file.")
    return OpenAICompatibleProvider(settings)
