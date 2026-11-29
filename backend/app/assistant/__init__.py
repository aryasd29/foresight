"""Ask Foresight: the language-model assistant.

Model-agnostic: any OpenAI-compatible endpoint (Groq for hosted open models,
Ollama locally, vLLM...). Facts come only from Foresight's tools; changes need a
service manager to press Apply.
"""
from .agent import Assistant
from .config import AISettings
from .core import ActionError, PendingActions
from .lane_tools import build


def create(settings: AISettings | None = None, provider=None) -> Assistant:
    actions = PendingActions()
    return Assistant(build(actions), actions, settings or AISettings.from_env(), provider)


__all__ = ["Assistant", "AISettings", "ActionError", "create"]
