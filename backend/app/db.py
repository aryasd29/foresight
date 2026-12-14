"""Foresight's database: one SQLite file (foresight.db) in the data folder.

What is kept where
------------------
* stores, users, links, audit  - one row per workshop, account, invite or reset link, audit entry
* days      - each workshop's current day (bays, cars, plan), saved as one JSON document, because the
              forecast and the optimiser work on it in memory as a whole
* activity  - every update to a day, one row each, kept for every day the workshop has run
* notices   - every notification, kept after it has left the bell
* settings  - the key that signs sign-in cookies

Each change to a day is saved in one transaction: the day, its new activity rows and its notifications are
written together or not at all. The database uses write-ahead logging, so reads never wait for a save.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

log = logging.getLogger("foresight.db")

SCHEMA = [
    # version 1
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE stores (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, start TEXT NOT NULL DEFAULT 'sample', created REAL NOT NULL);
    CREATE TABLE users (
        id TEXT PRIMARY KEY, store_id TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
        role TEXT NOT NULL, tech_id TEXT, password_hash TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
    CREATE INDEX users_store ON users (store_id);
    CREATE TABLE links (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, code_hash TEXT NOT NULL UNIQUE, store_id TEXT NOT NULL,
        role TEXT, tech_id TEXT, email TEXT, uid TEXT, created_by TEXT, created REAL NOT NULL,
        expires REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX links_store ON links (store_id, kind);
    CREATE TABLE days (
        store_id TEXT PRIMARY KEY, day_no INTEGER NOT NULL, state TEXT NOT NULL, saved_at REAL NOT NULL);
    CREATE TABLE activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT, store_id TEXT NOT NULL, day_no INTEGER NOT NULL, at REAL NOT NULL,
        clock REAL NOT NULL, agent TEXT NOT NULL, text TEXT NOT NULL, job_ids TEXT NOT NULL DEFAULT '[]', by TEXT);
    CREATE INDEX activity_day ON activity (store_id, day_no, id);
    CREATE TABLE notices (
        store_id TEXT NOT NULL, day_no INTEGER NOT NULL, id INTEGER NOT NULL, at REAL NOT NULL,
        recipient TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, handled_by TEXT, data TEXT NOT NULL,
        PRIMARY KEY (store_id, day_no, id));
    CREATE TABLE audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, store_id TEXT, user TEXT, action TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '');
    CREATE INDEX audit_store ON audit (store_id, id);
    """,
]


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        # one connection shared by the server's threads; the lock keeps them from interleaving
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.conn.row_factory = sqlite3.Row
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=10000"):
            self.conn.execute(f"PRAGMA {pragma}")
        self._upgrade()

    def _upgrade(self) -> None:
        with self._lock:
            have = self.conn.execute("PRAGMA user_version").fetchone()[0]
            for n, script in enumerate(SCHEMA[have:], start=have + 1):
                with self.transaction() as c:
                    for stmt in filter(str.strip, script.split(";")):
                        c.execute(stmt)
                    c.execute(f"PRAGMA user_version={n}")
                log.info("Database %s is at schema version %d.", self.path.name, n)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Everything inside is saved together, or (on an error) not at all."""
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def all(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def run(self, sql: str, params: tuple | dict = ()) -> int:
        """Run one statement in its own transaction. Returns the number of rows changed."""
        with self.transaction() as c:
            return c.execute(sql, params).rowcount

    def setting(self, key: str) -> str | None:
        r = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return r["value"] if r else None

    def set_setting(self, key: str, value: str) -> None:
        self.run("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (key, value))

    def close(self) -> None:
        with self._lock:
            self.conn.close()


# ---------------------------------------------------------------- moving the old JSON files in
def import_files(db: Database, data_dir: Path) -> list[str]:
    """Copy what earlier versions saved as files (stores.json, users.json, links.json, state-*.json,
    audit.log, secret.key) into an empty database. Runs once; the files are left as they were."""
    if db.setting("imported_files") is not None:
        return []
    done: list[str] = []
    now = time.time()

    def read(name: str) -> Any:
        f = data_dir / name
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        except ValueError:
            log.warning("Could not read %s, so it was not imported.", f)
            return None

    with db.transaction() as c:
        if (stores := read("stores.json")) is not None:
            c.executemany("INSERT OR IGNORE INTO stores (id, name, start, created) VALUES (?, ?, ?, ?)",
                          [(s["id"], s["name"], s.get("start", "sample"), now) for s in stores])
            done.append("stores.json")
        if (users := read("users.json")) is not None:
            c.executemany("INSERT OR IGNORE INTO users (id, store_id, email, name, role, tech_id, password_hash, created)"
                          " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                          [(u["id"], u["store_id"], u["email"], u["name"], u["role"], u.get("tech_id"),
                            u.get("password_hash", ""), now) for u in users])
            done.append("users.json")
        if (links := read("links.json")) is not None:
            c.executemany("INSERT OR IGNORE INTO links (id, kind, code_hash, store_id, role, tech_id, email, uid,"
                          " created_by, created, expires, used) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          [(x["id"], x["kind"], x["code_hash"], x["store_id"], x.get("role"), x.get("tech_id"),
                            x.get("email"), x.get("uid"), x.get("created_by"), x["created"], x["expires"],
                            int(x.get("used", False))) for x in links])
            done.append("links.json")
        for f in sorted(data_dir.glob("state-*.json")):
            snap = read(f.name)
            if not isinstance(snap, dict):
                continue
            sid = f.stem[len("state-"):]
            log_rows = snap.pop("log", [])
            notices = snap.pop("notices", [])
            c.execute("INSERT OR IGNORE INTO days (store_id, day_no, state, saved_at) VALUES (?, 1, ?, ?)",
                      (sid, json.dumps(snap), f.stat().st_mtime))
            # the file keeps the newest entry first; the table keeps them in the order they happened
            c.executemany("INSERT INTO activity (store_id, day_no, at, clock, agent, text, job_ids, by)"
                          " VALUES (?, 1, ?, ?, ?, ?, ?, ?)",
                          [(sid, now, e["time"], e["agent"], e["text"], json.dumps(e.get("job_ids", [])), e.get("by"))
                           for e in reversed(log_rows)])
            c.executemany("INSERT OR IGNORE INTO notices (store_id, day_no, id, at, recipient, kind, title, handled_by,"
                          " data) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?)",
                          [(sid, n["id"], n["at"], n["to"], n["kind"], n["title"], n.get("handled_by"), json.dumps(n))
                           for n in notices])
            done.append(f.name)
        audit = data_dir / "audit.log"
        if audit.exists():
            rows = []
            for line in audit.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                rows.append((r.get("at", now), r.get("store"), r.get("user"), r.get("action", ""), r.get("detail", "")))
            c.executemany("INSERT INTO audit (at, store_id, user, action, detail) VALUES (?, ?, ?, ?, ?)", rows)
            done.append("audit.log")
        key = data_dir / "secret.key"
        if key.exists() and key.read_text().strip():
            c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('secret_key', ?)", (key.read_text().strip(),))
            done.append("secret.key")
        c.execute("INSERT INTO settings (key, value) VALUES ('imported_files', ?)", (json.dumps(done),))
    if done:
        log.info("Moved %s into %s. The old files were left in place and are no longer used.",
                 ", ".join(done), db.path.name)
    return done
