"""Sign-in, sessions and roles.

* Passwords are stored as PBKDF2-SHA256 hashes with a random salt (standard library only).
* A session is an HMAC-signed token in an HttpOnly cookie. The secret comes from
  FORESIGHT_SECRET_KEY; without it one is made once and kept in the data folder, so
  sign-ins survive a restart. Changing a password ends that person's other sessions.
* As on any website, a browser is signed in as one person at a time: signing in ends the browser's
  previous session, and signing out ends it for good (ended sessions are kept in the database).
* One-click demo sign-in only ever opens the built-in demo accounts (DEMO_IDS).
* After 5 wrong passwords for one email, sign-in for that email pauses for 10 minutes.
* New people join through one-time invite links; forgotten passwords are reset through
  one-time links an admin makes. Links are stored only as hashes.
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
import re
import secrets
import threading
import time
from typing import Callable

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from .db import Database

log = logging.getLogger("foresight.auth")

COOKIE = "fs_session"
SESSION_HOURS = 12
PBKDF2_ROUNDS = 240_000

ROLES = ("admin", "manager", "technician", "viewer")
ROLE_LABEL = {"admin": "Admin", "manager": "Service manager", "technician": "Technician", "viewer": "View only"}

# permission -> roles that have it
PERMISSIONS: dict[str, set[str]] = {
    "view": set(ROLES),                       # open the app; without "view_all", only your own bay
    "view_all": {"admin", "manager", "viewer"},  # the whole workshop: every car, customer, technician and insight
    "ask": set(ROLES),                        # use Ask Foresight (about what you may see)
    "simulate": {"admin", "manager", "viewer"},  # what-ifs that change nothing
    "plan": {"admin", "manager"},             # re-plan, apply fixes, move cars, events, clock, autopilot
    "setup": {"admin", "manager"},            # bookings, technicians, load a day
    "report_own": {"admin", "manager", "technician"},  # report overruns and parts on a job
    "users": {"admin"},                       # manage accounts and roles
    "dealership": {"admin"},                  # open, add and close any workshop of the dealership, not just one
}


class User(BaseModel):
    id: str
    name: str
    email: str
    role: str
    # the workshop they work in. An admin covers the whole dealership: for them this is the workshop the screen
    # making the request has open (see Auth.current_user), or the one their account was made in.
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
    """Accounts, one row each in the users table. A production deployment would use the dealer group's
    identity provider."""

    COLS = "id, name, email, role, store_id, tech_id, password_hash"

    def __init__(self, db: Database):
        self.db = db

    def _user(self, r) -> User | None:
        return User(**dict(r)) if r else None

    def all(self, store_id: str | None = None) -> list[User]:
        if store_id is None:
            rows = self.db.all(f"SELECT {self.COLS} FROM users ORDER BY created, id")
        else:
            rows = self.db.all(f"SELECT {self.COLS} FROM users WHERE store_id = ? ORDER BY created, id", (store_id,))
        return [User(**dict(r)) for r in rows]

    def get(self, uid: str) -> User | None:
        return self._user(self.db.one(f"SELECT {self.COLS} FROM users WHERE id = ?", (uid,)))

    def by_email(self, email: str) -> User | None:
        return self._user(self.db.one(f"SELECT {self.COLS} FROM users WHERE lower(email) = lower(?)", (email.strip(),)))

    def add(self, user: User) -> User:
        try:
            self.db.run("INSERT INTO users (id, name, email, role, store_id, tech_id, password_hash, created)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (user.id, user.name, user.email, user.role, user.store_id, user.tech_id, user.password_hash,
                         time.time()))
        except self.db.duplicate_errors:
            raise ValueError("Someone with that email already has an account.") from None
        return user

    def update(self, uid: str, **changes) -> User:
        u = self.get(uid)
        if u is None:
            raise KeyError(uid)
        u = u.model_copy(update=changes)
        try:
            self.db.run("UPDATE users SET name = ?, email = ?, role = ?, store_id = ?, tech_id = ?, password_hash = ?"
                        " WHERE id = ?", (u.name, u.email, u.role, u.store_id, u.tech_id, u.password_hash, uid))
        except self.db.duplicate_errors:
            raise ValueError("Someone with that email already has an account.") from None
        return u

    def remove(self, uid: str) -> None:
        self.db.run("DELETE FROM users WHERE id = ?", (uid,))


DEMO_USERS = [
    # id, name, email, role, store, technician id
    ("neha", "Neha Rao", "neha@bnmotors.in", "manager", "s01", None),
    ("meena", "Meena", "meena@bnmotors.in", "technician", "s01", "meena"),
    ("vikram", "Vikram S", "vikram@bnmotors.in", "admin", "s01", None),
    ("sana", "Sana M", "sana@bnmotors.in", "viewer", "s01", None),
    ("joel", "Joel D", "joel@wfmotors.in", "manager", "s02", None),
]
# the only accounts one-click demo sign-in may open
DEMO_IDS = frozenset(d[0] for d in DEMO_USERS)
DEMO_ADMIN = "vikram"


def seed_demo_users(store: UserStore, password: str | None) -> str | None:
    """Create the demo accounts if there are no accounts yet. Returns the password used."""
    if store.all():
        return None
    pw = password or secrets.token_urlsafe(9)
    for uid, name, email, role, sid, tid in DEMO_USERS:
        try:
            store.add(User(id=uid, name=name, email=email, role=role, store_id=sid, tech_id=tid,
                           password_hash=hash_password(pw)))
        except ValueError:
            return None  # another copy of the server, starting at the same moment, made them first
    if not password:
        log.warning("Created demo accounts with a random password: %s (set FORESIGHT_DEMO_PASSWORD to choose one)", pw)
    return pw


def set_admin_password(store: UserStore, password: str | None) -> bool:
    """With FORESIGHT_ADMIN_PASSWORD set, the demo admin has that password and no one-click sign-in. It is checked
    every time the server starts, so changing the setting changes the password (and ends that admin's sign-ins).
    Returns whether the demo admin needs a password."""
    if not password:
        return False
    admin = store.get(DEMO_ADMIN)
    if admin and not verify_password(password, admin.password_hash):
        store.update(DEMO_ADMIN, password_hash=hash_password(password))
        log.info("The demo admin now has the password in FORESIGHT_ADMIN_PASSWORD.")
    return True


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def valid_email(email: str) -> bool:
    return bool(EMAIL.match(email.strip()))


def password_problem(password: str) -> str | None:
    if len(password) < 8:
        return "Use at least 8 characters for the password."
    if password.strip() == "" or len(set(password)) < 3:
        return "That password is too easy to guess. Mix a few different characters."
    return None


def _pv(user: User) -> str:
    """Changes whenever the password changes, so sessions issued before a password change stop working."""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:12]


# ---------------------------------------------------------------- sign-in limits
class Throttle:
    """Counts recent events per key and says how long to wait once there are too many: wrong passwords for an
    email, and how often one visitor may create workshops or ask the assistant. With a database the count is kept
    there, so every copy of the server sees the same count."""

    KEEP_S = 86400  # every limit shares one table, so rows stay for longer than any limit looks back

    def __init__(self, limit: int = 5, window_s: int = 600, db: Database | None = None):
        self.limit, self.window, self.db = limit, window_s, db
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        if self.db:
            return [r["at"] for r in self.db.all("SELECT at FROM sign_in_failures WHERE email = ? AND at > ? ORDER BY at",
                                                (key, now - self.window))]
        recent = [t for t in self._fails.get(key, []) if now - t < self.window]
        self._fails[key] = recent
        return recent

    def wait_s(self, key: str) -> int:
        with self._lock:
            now = time.time()
            recent = self._recent(key, now)
            return int(self.window - (now - recent[0])) + 1 if len(recent) >= self.limit else 0

    def fail(self, key: str) -> None:
        with self._lock:
            now = time.time()
            if self.db:
                with self.db.transaction() as c:
                    c.execute("INSERT INTO sign_in_failures (email, at) VALUES (?, ?)", (key, now))
                    c.execute("DELETE FROM sign_in_failures WHERE at < ?", (now - self.KEEP_S,))
            else:
                self._fails.setdefault(key, []).append(now)

    def take(self, key: str) -> int:
        """Use one turn. Returns 0, or the seconds to wait when the turns are used up."""
        wait = self.wait_s(key)
        if not wait:
            self.fail(key)
        return wait

    def clear(self, key: str) -> None:
        with self._lock:
            if self.db:
                self.db.run("DELETE FROM sign_in_failures WHERE email = ?", (key,))
            else:
                self._fails.pop(key, None)


# ---------------------------------------------------------------- invite and reset links
class Link(BaseModel):
    id: str
    kind: str                 # "invite" or "reset"
    code_hash: str
    store_id: str
    role: str | None = None   # invites: the role the new account gets
    tech_id: str | None = None
    email: str | None = None  # invites: optional, the only email that may use it
    uid: str | None = None    # resets: whose password it resets
    created_by: str | None = None
    created: float
    expires: float
    used: bool = False


class Links:
    """Invite and reset links, one row each. Used and expired links stay in the table as a record."""

    INVITE_DAYS = 7
    RESET_HOURS = 24
    COLS = "id, kind, code_hash, store_id, role, tech_id, email, uid, created_by, created, expires, used"

    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _hash(code: str) -> str:
        return hashlib.sha256(code.encode()).hexdigest()

    @staticmethod
    def _link(r) -> Link:
        d = dict(r)
        d["used"] = bool(d["used"])
        return Link(**d)

    def make(self, kind: str, store_id: str, created_by: str, **fields) -> tuple[Link, str]:
        code = secrets.token_urlsafe(18)
        life = self.INVITE_DAYS * 86400 if kind == "invite" else self.RESET_HOURS * 3600
        link = Link(id=secrets.token_hex(6), kind=kind, code_hash=self._hash(code), store_id=store_id,
                    created_by=created_by, created=time.time(), expires=time.time() + life, **fields)
        with self.db.transaction() as c:
            if kind == "reset":  # one live reset link per person
                c.execute("UPDATE links SET used = 1 WHERE kind = 'reset' AND uid = ?", (link.uid,))
            c.execute(f"INSERT INTO links ({self.COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (link.id, link.kind, link.code_hash, link.store_id, link.role, link.tech_id, link.email,
                       link.uid, link.created_by, link.created, link.expires, int(link.used)))
        return link, code

    def find(self, code: str) -> Link | None:
        # the code itself is never stored; looking up its hash reveals nothing about other links
        r = self.db.one(f"SELECT {self.COLS} FROM links WHERE code_hash = ?", (self._hash(code or ""),))
        if r is None or r["used"] or r["expires"] < time.time():
            return None
        return self._link(r)

    def use(self, link_id: str) -> None:
        self.db.run("UPDATE links SET used = 1 WHERE id = ?", (link_id,))

    def pending(self, store_id: str, kind: str = "invite") -> list[Link]:
        rows = self.db.all(f"SELECT {self.COLS} FROM links WHERE store_id = ? AND kind = ? AND used = 0 AND expires > ?"
                           " ORDER BY created DESC", (store_id, kind, time.time()))
        return [self._link(r) for r in rows]

    def remove(self, link_id: str, store_id: str) -> bool:
        return self.db.run("UPDATE links SET used = 1 WHERE id = ? AND store_id = ? AND used = 0",
                           (link_id, store_id)) > 0


# ---------------------------------------------------------------- sessions
class Sessions:
    """Signed session tokens. A token stays valid until it expires, unless it is ended first: by signing out,
    or by a new sign-in in the same browser. Ended sessions are kept in the database (when there is one), so
    a signed-out session stays signed out after a restart."""

    def __init__(self, secret: str | None, db: Database | None = None):
        if not secret:
            log.warning("FORESIGHT_SECRET_KEY is not set: using a random key, so sign-ins end when the server restarts.")
        self.key = (secret or secrets.token_hex(32)).encode()
        self.db = db
        self._revoked: dict[str, float] = {}

    def _sign(self, body: bytes) -> str:
        return base64.urlsafe_b64encode(hmac.new(self.key, body, hashlib.sha256).digest()).decode().rstrip("=")

    def issue(self, user: User) -> str:
        body = base64.urlsafe_b64encode(json.dumps(
            {"uid": user.id, "exp": int(time.time() + SESSION_HOURS * 3600), "sid": secrets.token_hex(8),
             "pv": _pv(user)}).encode()).decode()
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
        if data.get("exp", 0) < time.time() or self._ended(data.get("sid")):
            return None
        return data

    def _ended(self, sid: str | None) -> bool:
        if sid in self._revoked:
            return True
        return bool(sid and self.db and self.db.one("SELECT 1 FROM ended_sessions WHERE sid = ?", (sid,)))

    def revoke(self, token: str | None) -> None:
        data = self.read(token)
        if not data:
            return
        now = time.time()
        if self.db:
            with self.db.transaction() as c:
                c.execute("INSERT OR IGNORE INTO ended_sessions (sid, expires) VALUES (?, ?)", (data["sid"], data["exp"]))
                c.execute("DELETE FROM ended_sessions WHERE expires < ?", (now,))
        else:
            self._revoked[data["sid"]] = data["exp"]
            for k in [k for k, exp in self._revoked.items() if exp < now]:
                del self._revoked[k]


class Auth:
    def __init__(self, users: UserStore, sessions: Sessions, demo_login: bool, links: Links | None = None,
                 signup: bool = True, throttle: Throttle | None = None, admin_locked: bool = False):
        self.users, self.sessions, self.demo_login = users, sessions, demo_login
        self.admin_locked = admin_locked  # the demo admin signs in with a password, not one click
        self.links = links
        self.signup = signup
        self.throttle = throttle or Throttle()
        # (the workshop an admin's account was made in, the one they ask to open) -> is it the same dealership?
        self.may_open: Callable[[str, str], bool] = lambda mine, other: False

    def needs_password(self, uid: str) -> bool:
        return self.admin_locked and uid == DEMO_ADMIN

    def session_user(self, token: str | None) -> User | None:
        data = self.sessions.read(token)
        user = self.users.get(data["uid"]) if data else None
        if user is None or data.get("pv") != _pv(user):
            return None
        return user

    def current_user(self, request: Request) -> User:
        user = self.session_user(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(status_code=401, detail="Please sign in.")
        return self._at_workshop(user, request)

    def _at_workshop(self, user: User, request: Request) -> User:
        """An admin runs every workshop of the dealership and each of their screens has one open, named in the
        X-Workshop header (the live connection can't send headers, so it uses ?workshop=). It belongs to the
        screen, not the account, so one laptop changing workshop never changes another's. Everyone else is always
        in their own workshop, whatever a request says."""
        asked = request.headers.get("x-workshop") or request.query_params.get("workshop")
        if not asked or asked == user.store_id or not user.can("dealership"):
            return user
        if not self.may_open(user.store_id, asked):
            raise HTTPException(status_code=410, detail="That workshop isn't in your dealership, or it has been closed.")
        return user.model_copy(update={"store_id": asked})

    def require(self, permission: str) -> Callable[..., User]:
        def dep(user: User = Depends(self.current_user)) -> User:
            if not user.can(permission):
                raise HTTPException(status_code=403, detail=f"Your role ({ROLE_LABEL[user.role]}) can't do that.")
            return user
        return dep


def _secret(db: Database) -> str:
    """FORESIGHT_SECRET_KEY if set, otherwise a key made once and kept in the database."""
    if os.environ.get("FORESIGHT_SECRET_KEY"):
        return os.environ["FORESIGHT_SECRET_KEY"]
    key = db.setting("secret_key")
    if not key:
        # if another copy of the server makes one at the same moment, the first one saved wins for both
        db.run("INSERT OR IGNORE INTO settings (key, value) VALUES ('secret_key', ?)", (secrets.token_hex(32),))
        key = db.setting("secret_key")
        log.info("Made a signing key and kept it in the database, so sign-ins survive restarts.")
    return key


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).lower() in ("1", "true", "yes")


def from_env(db: Database) -> Auth:
    users = UserStore(db)
    seed_demo_users(users, os.environ.get("FORESIGHT_DEMO_PASSWORD") or None)
    return Auth(users, Sessions(_secret(db), db), _flag("FORESIGHT_DEMO_LOGIN", "1"), Links(db), _flag("FORESIGHT_SIGNUP", "1"),
                Throttle(db=db), set_admin_password(users, os.environ.get("FORESIGHT_ADMIN_PASSWORD") or None))
