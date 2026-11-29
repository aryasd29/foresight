"""Sign-in, sessions and roles.

* Passwords are stored as PBKDF2-SHA256 hashes with a random salt (standard library only).
* A session is an HMAC-signed token in an HttpOnly cookie. The secret comes from
  FORESIGHT_SECRET_KEY; without it a random one is made at start-up, so sessions
  end when the server restarts.
* Every API route asks for a permission, never a role, so the role table below is
  the one place that decides who may do what.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

log = logging.getLogger("foresight.auth")

COOKIE = "fs_session"
SESSION_HOURS = 12
PBKDF2_ROUNDS = 240_000

ROLES = ("admin", "manager", "technician", "viewer")
ROLE_LABEL = {"admin": "Admin", "manager": "Service manager", "technician": "Technician", "viewer": "View only"}

# permission -> roles that have it
PERMISSIONS: dict[str, set[str]] = {
    "view": set(ROLES),                       # see today's lane, forecast, insights
    "ask": set(ROLES),                        # use Ask Foresight (read-only tools)
    "simulate": {"admin", "manager", "viewer"},  # what-ifs that change nothing
    "plan": {"admin", "manager"},             # re-plan, apply fixes, move cars, events, clock, autopilot
    "setup": {"admin", "manager"},            # bookings, technicians, load a day
    "report_own": {"admin", "manager", "technician"},  # report overruns and parts on a job
    "users": {"admin"},                       # manage accounts and roles
}


class User(BaseModel):
    id: str
    name: str
    email: str
    role: str
    store_id: str
    tech_id: str | None = None
    password_hash: str = ""

    def can(self, permission: str) -> bool:
        return self.role in PERMISSIONS.get(permission, set())

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "email": self.email, "role": self.role,
                "role_label": ROLE_LABEL[self.role], "store_id": self.store_id, "tech_id": self.tech_id,
                "permissions": sorted(p for p in PERMISSIONS if self.can(p))}


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, want = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(rounds))
        return hmac.compare_digest(dk, base64.b64decode(want))
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------- user store
class UserStore:
    """Accounts in a JSON file. A production deployment would use the dealer group's identity provider."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._users: dict[str, User] = {}
        if path.exists():
            self._users = {u["id"]: User(**u) for u in json.loads(path.read_text())}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([u.model_dump() for u in self._users.values()], indent=1))
        tmp.replace(self.path)

    def all(self, store_id: str | None = None) -> list[User]:
        return [u for u in self._users.values() if store_id is None or u.store_id == store_id]

    def get(self, uid: str) -> User | None:
        return self._users.get(uid)

    def by_email(self, email: str) -> User | None:
        e = email.strip().lower()
        return next((u for u in self._users.values() if u.email.lower() == e), None)

    def add(self, user: User) -> User:
        with self._lock:
            if user.id in self._users or self.by_email(user.email):
                raise ValueError("Someone with that email already has an account.")
            self._users[user.id] = user
            self._save()
        return user

    def update(self, uid: str, **changes) -> User:
        with self._lock:
            u = self._users[uid]
            self._users[uid] = u.model_copy(update=changes)
            self._save()
            return self._users[uid]

    def remove(self, uid: str) -> None:
        with self._lock:
            self._users.pop(uid, None)
            self._save()


DEMO_USERS = [
    # id, name, email, role, store, technician id
    ("neha", "Neha Rao", "neha@bnmotors.in", "manager", "s01", None),
    ("meena", "Meena", "meena@bnmotors.in", "technician", "s01", "meena"),
    ("vikram", "Vikram S", "vikram@bnmotors.in", "admin", "s01", None),
    ("sana", "Sana M", "sana@bnmotors.in", "viewer", "s01", None),
    ("joel", "Joel D", "joel@wfmotors.in", "manager", "s02", None),
]


def seed_demo_users(store: UserStore, password: str | None) -> str | None:
    """Create the demo accounts if there are no accounts yet. Returns the password used."""
    if store.all():
        return None
    pw = password or secrets.token_urlsafe(9)
    for uid, name, email, role, sid, tid in DEMO_USERS:
        store.add(User(id=uid, name=name, email=email, role=role, store_id=sid, tech_id=tid, password_hash=hash_password(pw)))
    if not password:
        log.warning("Created demo accounts with a random password: %s (set FORESIGHT_DEMO_PASSWORD to choose one)", pw)
    return pw


# ---------------------------------------------------------------- sessions
class Sessions:
    def __init__(self, secret: str | None):
        if not secret:
            log.warning("FORESIGHT_SECRET_KEY is not set: using a random key, so sign-ins end when the server restarts.")
        self.key = (secret or secrets.token_hex(32)).encode()
        self._revoked: dict[str, float] = {}

    def _sign(self, body: bytes) -> str:
        return base64.urlsafe_b64encode(hmac.new(self.key, body, hashlib.sha256).digest()).decode().rstrip("=")

    def issue(self, user: User) -> str:
        body = base64.urlsafe_b64encode(json.dumps(
            {"uid": user.id, "exp": int(time.time() + SESSION_HOURS * 3600), "sid": secrets.token_hex(8)}).encode()).decode()
        return f"{body}.{self._sign(body.encode())}"

    def read(self, token: str | None) -> dict | None:
        if not token or "." not in token:
            return None
        body, sig = token.rsplit(".", 1)
        if not hmac.compare_digest(sig, self._sign(body.encode())):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except ValueError:
            return None
        if data.get("exp", 0) < time.time() or data.get("sid") in self._revoked:
            return None
        return data

    def revoke(self, token: str | None) -> None:
        data = self.read(token)
        if data:
            self._revoked[data["sid"]] = data["exp"]
            now = time.time()
            for k in [k for k, exp in self._revoked.items() if exp < now]:
                del self._revoked[k]


class Auth:
    def __init__(self, users: UserStore, sessions: Sessions, demo_login: bool):
        self.users, self.sessions, self.demo_login = users, sessions, demo_login

    def current_user(self, request: Request) -> User:
        data = self.sessions.read(request.cookies.get(COOKIE))
        user = self.users.get(data["uid"]) if data else None
        if user is None:
            raise HTTPException(status_code=401, detail="Please sign in.")
        return user

    def require(self, permission: str) -> Callable[..., User]:
        def dep(user: User = Depends(self.current_user)) -> User:
            if not user.can(permission):
                raise HTTPException(status_code=403, detail=f"Your role ({ROLE_LABEL[user.role]}) can't do that.")
            return user
        return dep


def from_env(data_dir: Path) -> Auth:
    users = UserStore(data_dir / "users.json")
    seed_demo_users(users, os.environ.get("FORESIGHT_DEMO_PASSWORD") or None)
    demo = os.environ.get("FORESIGHT_DEMO_LOGIN", "1").lower() in ("1", "true", "yes")
    return Auth(users, Sessions(os.environ.get("FORESIGHT_SECRET_KEY")), demo)
