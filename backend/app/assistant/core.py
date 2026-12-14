"""Tool registry, conversation memory and pending actions for Ask Foresight.

Every tool has a permission level that maps onto the app's role table:
  read      -> "ask"       look things up
  simulate  -> "simulate"  try a change on a copy of the day; nothing real changes
  change    -> "plan"      propose a real change; it happens only when a manager presses Apply
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from ..auth import User
from ..lane import Lane, LaneError

log = logging.getLogger("foresight.assistant")

Level = Literal["read", "simulate", "change"]
LEVEL_PERMISSION = {"read": "ask", "simulate": "simulate", "change": "plan"}
ACTION_TTL_S = 15 * 60


class ToolError(Exception):
    """A tool failed for a reason the model and the user should hear."""


# ---------------------------------------------------------------- conversations
@dataclass
class Conversation:
    id: str
    user_id: str
    store_id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    focus: dict[str, str] = field(default_factory=dict)
    updated: float = field(default_factory=time.time)


class Conversations:
    def __init__(self, max_messages: int = 30, ttl_s: float = 10 * 3600):
        self.max_messages, self.ttl_s = max_messages, ttl_s
        self._items: dict[str, Conversation] = {}
        self._lock = threading.Lock()

    def get(self, cid: str | None, user: User) -> Conversation:
        with self._lock:
            now = time.time()
            for k in [k for k, c in self._items.items() if now - c.updated > self.ttl_s]:
                del self._items[k]
            c = self._items.get(cid or "")
            if c is None or c.user_id != user.id or c.store_id != user.store_id:
                c = Conversation(uuid.uuid4().hex, user.id, user.store_id)
                self._items[c.id] = c
            c.updated = now
            return c

    def trim(self, c: Conversation) -> None:
        if len(c.messages) <= self.max_messages:
            return
        cut = len(c.messages) - self.max_messages
        while cut < len(c.messages) and c.messages[cut].get("role") != "user":
            cut += 1  # never keep a tool result without the call that asked for it
        c.messages = c.messages[cut:]


# ---------------------------------------------------------------- pending actions
@dataclass
class PendingAction:
    id: str
    kind: str
    params: dict[str, Any]
    summary: str
    store_id: str
    proposed_by: str
    created: float = field(default_factory=time.time)
    status: str = "pending"  # pending | applied | rejected | expired | failed
    detail: str | None = None

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "summary": self.summary, "status": self.status, "detail": self.detail}


class ActionError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


Executor = Callable[[Lane, dict[str, Any]], str]


class PendingActions:
    def __init__(self) -> None:
        self._items: dict[str, PendingAction] = {}
        self._exec: dict[str, Executor] = {}
        self._lock = threading.Lock()

    def executor(self, kind: str):
        def deco(fn: Executor) -> Executor:
            self._exec[kind] = fn
            return fn
        return deco

    def create(self, user: User, kind: str, params: dict[str, Any], summary: str) -> PendingAction:
        if kind not in self._exec:
            raise ValueError(f"no executor for {kind}")
        a = PendingAction(uuid.uuid4().hex[:12], kind, params, summary, user.store_id, user.name)
        with self._lock:
            self._items[a.id] = a
        return a

    def _get(self, aid: str, user: User) -> PendingAction:
        a = self._items.get(aid)
        if a is None or a.store_id != user.store_id:
            raise ActionError("That suggestion no longer exists.", 404)
        return a

    def confirm(self, aid: str, user: User, lane: Lane) -> PendingAction:
        if not user.can("plan"):
            raise ActionError("Only a service manager or admin can apply changes.", 403)
        with self._lock:
            a = self._get(aid, user)
            if a.status != "pending":
                raise ActionError(f"This suggestion was already {a.status}.", 409)
            if time.time() - a.created > ACTION_TTL_S:
                a.status = "expired"
                raise ActionError("This suggestion is more than 15 minutes old. Ask again for a fresh one.", 409)
            try:
                with lane.acting(user.name, user.id, user.tech_id, user.role):
                    a.detail = self._exec[a.kind](lane, a.params)
                a.status = "applied"
            except (LaneError, ToolError) as e:
                a.status, a.detail = "failed", str(e)
                raise ActionError(str(e), 409) from e
        return a

    def reject(self, aid: str, user: User) -> PendingAction:
        with self._lock:
            a = self._get(aid, user)
            if a.status != "pending":
                raise ActionError(f"This suggestion was already {a.status}.", 409)
            a.status = "rejected"
        return a


# ---------------------------------------------------------------- tools
@dataclass
class ToolContext:
    user: User
    lane: Lane
    conversation: Conversation
    actions: PendingActions


@dataclass
class Tool:
    name: str
    description: str
    params: type[BaseModel]
    level: Level
    fn: Callable[[ToolContext, Any], dict[str, Any]]

    def schema(self) -> dict[str, Any]:
        p = self.params.model_json_schema()
        p.pop("title", None)
        for v in p.get("properties", {}).values():
            v.pop("title", None)
        p.setdefault("properties", {})
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": p}}


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}

    def tool(self, name: str, description: str, params: type[BaseModel], level: Level = "read"):
        def deco(fn):
            self.tools[name] = Tool(name, description, params, level, fn)
            return fn
        return deco

    def for_user(self, user: User) -> list[Tool]:
        return [t for t in self.tools.values() if user.can(LEVEL_PERMISSION[t.level])]

    def call(self, name: str, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        t = self.tools.get(name)
        if t is None:
            return {"error": f"There is no tool called '{name}'."}
        if not ctx.user.can(LEVEL_PERMISSION[t.level]):
            return {"error": f"{ctx.user.name}'s role is not allowed to use {name}.", "not_allowed": True}
        try:
            parsed = t.params.model_validate(args or {})
        except ValidationError as e:
            return {"error": f"Invalid arguments for {name}: " + "; ".join(
                f"{'.'.join(map(str, x['loc'])) or 'input'}: {x['msg']}" for x in e.errors())}
        try:
            return t.fn(ctx, parsed)
        except (ToolError, LaneError) as e:
            return {"error": str(e)}
        except Exception:  # a tool bug must never break the conversation
            log.exception("tool %s failed", name)
            return {"error": f"{name} failed unexpectedly; the details are in the server log."}
