"""Tool registry, conversation memory and pending actions for Ask Foresight.

Every tool has a permission level that maps onto the app's role table:
  read      -> "ask"       look things up; a technician gets only the cars in their own bay
  workshop  -> "view_all"  look up things about the whole workshop
  simulate  -> "simulate"  try a change on a copy of the day; nothing real changes
  change    -> "plan"      propose a real change; it happens only when a manager presses Apply
  dealership -> "dealership"  compare the dealership's workshops (admins)
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from ..auth import User
from ..db import Database
from ..lane import Lane, LaneError

log = logging.getLogger("foresight.assistant")

Level = Literal["read", "workshop", "simulate", "change", "dealership"]
LEVEL_PERMISSION = {"read": "ask", "workshop": "view_all", "simulate": "simulate", "change": "plan", "dealership": "dealership"}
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
    """With a database, conversations are kept there, so any copy of the server can carry one on."""

    def __init__(self, max_messages: int = 30, ttl_s: float = 10 * 3600, db: Database | None = None):
        self.max_messages, self.ttl_s, self.db = max_messages, ttl_s, db
        self._items: dict[str, Conversation] = {}
        self._lock = threading.Lock()

    def _load(self, cid: str) -> Conversation | None:
        if not self.db:
            return self._items.get(cid)
        r = self.db.one("SELECT data FROM conversations WHERE id = ?", (cid,))
        return Conversation(**json.loads(r["data"])) if r else None

    def get(self, cid: str | None, user: User) -> Conversation:
        with self._lock:
            now = time.time()
            if self.db:
                self.db.run("DELETE FROM conversations WHERE updated < ?", (now - self.ttl_s,))
            else:
                for k in [k for k, c in self._items.items() if now - c.updated > self.ttl_s]:
                    del self._items[k]
            c = self._load(cid or "") if cid else None
            if c is None or c.user_id != user.id or c.store_id != user.store_id or now - c.updated > self.ttl_s:
                c = Conversation(uuid.uuid4().hex, user.id, user.store_id)
                self._items[c.id] = c
            c.updated = now
            return c

    def save(self, c: Conversation) -> None:
        if not self.db:
            return
        self.db.run("INSERT INTO conversations (id, user_id, store_id, data, updated) VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT (id) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                    (c.id, c.user_id, c.store_id, json.dumps(asdict(c), default=str), c.updated))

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
    """The Apply buttons the assistant has offered. With a database they are kept there, so the button works
    whichever copy of the server receives the click, and only once even if two clicks arrive together."""

    def __init__(self, db: Database | None = None) -> None:
        self.db = db
        self._items: dict[str, PendingAction] = {}
        self._exec: dict[str, Executor] = {}
        self._lock = threading.Lock()

    def _save(self, a: PendingAction) -> None:
        if self.db:
            self.db.run("INSERT INTO pending_actions (id, store_id, status, data, created) VALUES (?, ?, ?, ?, ?)"
                        " ON CONFLICT (id) DO UPDATE SET status = excluded.status, data = excluded.data",
                        (a.id, a.store_id, a.status, json.dumps(asdict(a), default=str), a.created))
        else:
            self._items[a.id] = a

    def _claim(self, a: PendingAction) -> bool:
        """Mark it as being applied, if nobody else has. True if this request got it."""
        if not self.db:
            return a.status == "pending"
        return self.db.run("UPDATE pending_actions SET status = 'applying' WHERE id = ? AND status = 'pending'",
                           (a.id,)) == 1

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
            if self.db:
                self.db.run("DELETE FROM pending_actions WHERE created < ?", (time.time() - 24 * 3600,))
            self._save(a)
        return a

    def _get(self, aid: str, user: User) -> PendingAction:
        if self.db:
            r = self.db.one("SELECT data, status FROM pending_actions WHERE id = ?", (aid,))
            a = PendingAction(**{**json.loads(r["data"]), "status": r["status"]}) if r else None
        else:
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
                raise ActionError(f"This suggestion was already {'being applied' if a.status == 'applying' else a.status}.", 409)
            if time.time() - a.created > ACTION_TTL_S:
                a.status = "expired"
                self._save(a)
                raise ActionError("This suggestion is more than 15 minutes old. Ask again for a fresh one.", 409)
            if not self._claim(a):
                raise ActionError("This suggestion was already applied.", 409)
            try:
                with lane.acting(user.name, user.id, user.tech_id, user.role):
                    a.detail = self._exec[a.kind](lane, a.params)
                a.status = "applied"
            except (LaneError, ToolError) as e:
                a.status, a.detail = "failed", str(e)
                raise ActionError(str(e), 409) from e
            except BaseException as e:
                a.status, a.detail = "failed", "Something went wrong while applying it."
                raise e
            finally:
                self._save(a)
        return a

    def reject(self, aid: str, user: User) -> PendingAction:
        with self._lock:
            a = self._get(aid, user)
            if a.status != "pending":
                raise ActionError(f"This suggestion was already {a.status}.", 409)
            a.status = "rejected"
            self._save(a)
        return a


# ---------------------------------------------------------------- tools
@dataclass
class Dealership:
    """Which workshop the answers are about, and the dealership's other ones, so they are never mixed up."""
    open: str                                     # the workshop on this screen
    others: list[str]                             # the dealership's other workshops, by name
    # admins only: every workshop's day in a few numbers, as the Dealership page shows them
    overview: Callable[[], list[dict[str, Any]]] | None = None

    def asked_about(self, text: str) -> list[str]:
        """The other workshops a question names."""
        t = text.lower()
        return [n for n in self.others if n.lower() in t]


@dataclass
class ToolContext:
    user: User
    lane: Lane
    conversation: Conversation
    actions: PendingActions
    dealership: Dealership | None = None

    @property
    def sees_all(self) -> bool:
        return self.user.can("view_all")

    def day(self) -> dict[str, Any]:
        """Today as this person may see it. Read tools answer from this, never from the lane directly."""
        return self.lane.state() if self.sees_all else self.lane.bay_state(self.user.tech_id)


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
