"""Ask Foresight: the language-model assistant.

Model-agnostic: any OpenAI-compatible endpoint (Groq for hosted open models,
Ollama locally, vLLM...). Facts come only from Foresight's tools; changes need a
service manager to press Apply.
"""
from .agent import Assistant
from .config import AISettings
from .core import ActionError, Dealership, PendingActions
from .lane_tools import build


def create(settings: AISettings | None = None, provider=None, db=None) -> Assistant:
    """With `db`, conversations and the Apply buttons are kept in the database (needed when several copies of
    the server run, as when hosted); without it they live in memory."""
    actions = PendingActions(db)
    return Assistant(build(actions), actions, settings or AISettings.from_env(), provider, db=db)


__all__ = ["Assistant", "AISettings", "ActionError", "Dealership", "create"]
