"""Foresight's database.

* On a laptop or a single server: one SQLite file, foresight.db, in the data folder. Nothing to install.
* Hosted (for example on Vercel with Supabase): Postgres, when DATABASE_URL is set. Several copies of the
  server can then run at once and share it.

Both run the same SQL. Queries are written for SQLite (`?` placeholders, `INSERT OR IGNORE`) and translated
for Postgres in one place, `_to_postgres`.

What is kept where
------------------
* stores, users, links, audit  - one row per workshop, account, invite or reset link, audit entry. Workshops with
              the same `dealer_id` belong to one dealership; `closed` is when its admin closed a workshop
* days      - each workshop's current day (bays, cars, plan), saved as one JSON document, because the
              forecast and the optimiser work on it in memory as a whole. `rev` goes up with every save, so
              a server copy can tell when another one has changed the day.
* activity  - every update to a day, one row each, kept for every day the workshop has run
* notices   - every notification, kept after it has left the bell
* ended_sessions    - sign-ins that were signed out before they expired
* sign_in_failures  - recent wrong passwords, for the sign-in pause
* conversations, pending_actions  - the assistant's conversations and the Apply buttons it offered
* settings  - the key that signs sign-in cookies (when FORESIGHT_SECRET_KEY isn't set)

Each change to a day is saved in one transaction: the day, its new activity rows and its notifications are
written together or not at all.
"""
from __future__ import annotations

import json
import logging
import os
import re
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
    # version 2: sessions that were signed out (or replaced by a new sign-in) before they expired
    """
    CREATE TABLE ended_sessions (sid TEXT PRIMARY KEY, expires REAL NOT NULL);
    """,
    # version 3: what used to live only in the server's memory, so several server copies can share it
    """
    ALTER TABLE days ADD COLUMN rev INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE sign_in_failures (email TEXT NOT NULL, at REAL NOT NULL);
    CREATE INDEX sign_in_failures_email ON sign_in_failures (email);
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, store_id TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL);
    CREATE TABLE pending_actions (
        id TEXT PRIMARY KEY, store_id TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL);
    """,
    # version 4: workshops belong to a dealership. The two demo workshops share one; every other workshop that
    # already exists becomes a dealership of its own, so nobody can suddenly see somebody else's.
    """
    ALTER TABLE stores ADD COLUMN dealer_id TEXT;
    ALTER TABLE stores ADD COLUMN closed REAL;
    UPDATE stores SET dealer_id = CASE WHEN id = 's02' THEN 's01' ELSE id END;
    """,
]

# The same tables for Postgres. Times are DOUBLE PRECISION (Postgres's REAL is too coarse for a timestamp).
# Every table has row-level security switched on with no policies, and the public roles of a hosted Postgres
# such as Supabase get no access: only Foresight's own server (the table owner) reads and writes them.
PG_SCHEMA = [
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE stores (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, start TEXT NOT NULL DEFAULT 'sample', created DOUBLE PRECISION NOT NULL);
    CREATE TABLE users (
        id TEXT PRIMARY KEY, store_id TEXT NOT NULL, email TEXT NOT NULL, name TEXT NOT NULL,
        role TEXT NOT NULL, tech_id TEXT, password_hash TEXT NOT NULL DEFAULT '', created DOUBLE PRECISION NOT NULL);
    CREATE UNIQUE INDEX users_email ON users (lower(email));
    CREATE INDEX users_store ON users (store_id);
    CREATE TABLE links (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, code_hash TEXT NOT NULL UNIQUE, store_id TEXT NOT NULL,
        role TEXT, tech_id TEXT, email TEXT, uid TEXT, created_by TEXT, created DOUBLE PRECISION NOT NULL,
        expires DOUBLE PRECISION NOT NULL, used INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX links_store ON links (store_id, kind);
    CREATE TABLE days (
        store_id TEXT PRIMARY KEY, day_no INTEGER NOT NULL, state TEXT NOT NULL, saved_at DOUBLE PRECISION NOT NULL,
        rev INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE activity (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, store_id TEXT NOT NULL, day_no INTEGER NOT NULL,
        at DOUBLE PRECISION NOT NULL, clock DOUBLE PRECISION NOT NULL, agent TEXT NOT NULL, text TEXT NOT NULL,
        job_ids TEXT NOT NULL DEFAULT '[]', by TEXT);
    CREATE INDEX activity_day ON activity (store_id, day_no, id);
    CREATE TABLE notices (
        store_id TEXT NOT NULL, day_no INTEGER NOT NULL, id INTEGER NOT NULL, at DOUBLE PRECISION NOT NULL,
        recipient TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, handled_by TEXT, data TEXT NOT NULL,
        PRIMARY KEY (store_id, day_no, id));
    CREATE TABLE audit (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, at DOUBLE PRECISION NOT NULL, store_id TEXT,
        "user" TEXT, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
    CREATE INDEX audit_store ON audit (store_id, id);
    CREATE TABLE ended_sessions (sid TEXT PRIMARY KEY, expires DOUBLE PRECISION NOT NULL);
    CREATE TABLE sign_in_failures (email TEXT NOT NULL, at DOUBLE PRECISION NOT NULL);
    CREATE INDEX sign_in_failures_email ON sign_in_failures (email);
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, store_id TEXT NOT NULL, data TEXT NOT NULL,
        updated DOUBLE PRECISION NOT NULL);
    CREATE TABLE pending_actions (
        id TEXT PRIMARY KEY, store_id TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL,
        created DOUBLE PRECISION NOT NULL);
    DO $$
    DECLARE t TEXT;
    BEGIN
        FOREACH t IN ARRAY ARRAY['settings', 'stores', 'users', 'links', 'days', 'activity', 'notices', 'audit',
                                 'ended_sessions', 'sign_in_failures', 'conversations', 'pending_actions'] LOOP
            EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                EXECUTE format('REVOKE ALL ON TABLE %I FROM anon', t);
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                EXECUTE format('REVOKE ALL ON TABLE %I FROM authenticated', t);
            END IF;
        END LOOP;
    END $$;
    """,
    # version 2: the same as version 4 above
    """
    ALTER TABLE stores ADD COLUMN dealer_id TEXT;
    ALTER TABLE stores ADD COLUMN closed DOUBLE PRECISION;
    UPDATE stores SET dealer_id = CASE WHEN id = 's02' THEN 's01' ELSE id END;
    """,
]


def _to_postgres(sql: str, with_params: bool = True) -> str:
    """SQLite-flavoured SQL to Postgres: `?` placeholders become `%s`, `INSERT OR IGNORE` becomes
    `INSERT ... ON CONFLICT DO NOTHING`. Without parameters, `%` is left alone (nothing is substituted)."""
    s = sql.replace("%", "%%").replace("?", "%s") if with_params else sql
    if re.match(r"\s*INSERT OR IGNORE\b", s, re.IGNORECASE):
        s = re.sub(r"INSERT OR IGNORE", "INSERT", s, count=1, flags=re.IGNORECASE) + " ON CONFLICT DO NOTHING"
    return s


def _to_sqlite(sql: str) -> str:
    # SQLite locks the whole database for a write transaction, so row locks aren't needed (or understood)
    return re.sub(r"\s+FOR UPDATE\b", "", sql, flags=re.IGNORECASE)


class DatabaseUnreachable(RuntimeError):
    """The database in DATABASE_URL can't be reached or refused the sign-in."""


def _userinfo(url: str) -> tuple[str, str, str, str]:
    """Split a connection URL as people paste it: (scheme, user, password, rest). The password ends at the
    LAST @, so a password containing @, : or / still comes out whole."""
    scheme, sep, rest = url.partition("://")
    if not sep or "@" not in rest:
        return url, "", "", ""
    info, _, after = rest.rpartition("@")
    user, _, password = info.partition(":")
    return scheme + "://", user, password, after


def _normalise_url(url: str) -> str:
    """Percent-encode the user and password, so a password with @, # or / works as pasted."""
    from urllib.parse import quote, unquote
    scheme, user, password, after = _userinfo(url)
    if not after:
        return url
    return f"{scheme}{quote(unquote(user), safe='')}:{quote(unquote(password), safe='')}@{after}"


def _without_secrets(text: str, url: str = "") -> str:
    """An error message that is safe to show: no password (or any piece of it), no full connection string."""
    from urllib.parse import quote, unquote
    if url:
        _, user, password, after = _userinfo(url)
        secrets_ = {url, _normalise_url(url)}
        if password:
            plain = unquote(password)
            secrets_ |= {password, plain, quote(plain, safe="")}
            secrets_ |= {piece for piece in plain.replace(":", "@").replace("/", "@").split("@") if len(piece) >= 3}
        for secret in sorted(secrets_, key=len, reverse=True):
            if secret:
                text = text.replace(secret, "***")
    text = re.sub(r"(password\s*=\s*)\S+", r"\1***", text, flags=re.IGNORECASE)
    text = re.sub(r"://[^\s]*@", "://***@", text)
    return " ".join(text.split())[:400]


class Conn:
    """A connection inside a transaction (or for one statement). Takes the SQLite-flavoured SQL used across
    the app and runs it on whichever database this is."""

    def __init__(self, raw: Any, postgres: bool):
        self.raw, self.postgres = raw, postgres

    def execute(self, sql: str, params: tuple | dict = ()):
        if self.postgres:
            if not params:
                return self.raw.execute(_to_postgres(sql, with_params=False))
            return self.raw.execute(_to_postgres(sql), params)
        return self.raw.execute(_to_sqlite(sql), params)

    def executemany(self, sql: str, rows: list) -> None:
        if not rows:
            return
        if self.postgres:
            with self.raw.cursor() as cur:
                cur.executemany(_to_postgres(sql), rows)
        else:
            self.raw.executemany(_to_sqlite(sql), rows)


class Database:
    """What the rest of the app uses. `transaction()` can be nested: an inner one joins the outer one, so a
    whole request (lock the day, change it, save it) can be one transaction."""

    kind = "?"
    label = "?"
    # True when several copies of the server may use this database at once
    shared = False
    # what the database raises when a row breaks a unique rule (an email that is already taken)
    duplicate_errors: tuple[type[BaseException], ...] = ()

    def __init__(self) -> None:
        self._local = threading.local()

    # subclasses provide these two
    @contextmanager
    def _begin(self) -> Iterator[Conn]:
        raise NotImplementedError
        yield  # pragma: no cover

    @contextmanager
    def _single(self) -> Iterator[Conn]:
        raise NotImplementedError
        yield  # pragma: no cover

    @contextmanager
    def transaction(self) -> Iterator[Conn]:
        """Everything inside is saved together, or (on an error) not at all."""
        current = getattr(self._local, "conn", None)
        if current is not None:
            yield current
            return
        with self._begin() as c:
            self._local.conn = c
            try:
                yield c
            finally:
                self._local.conn = None

    @property
    def in_transaction(self) -> bool:
        return getattr(self._local, "conn", None) is not None

    @contextmanager
    def _conn(self) -> Iterator[Conn]:
        current = getattr(self._local, "conn", None)
        if current is not None:
            yield current
        else:
            with self._single() as c:
                yield c

    def all(self, sql: str, params: tuple | dict = ()) -> list[Any]:
        with self._conn() as c:
            return list(c.execute(sql, params).fetchall())

    def one(self, sql: str, params: tuple | dict = ()) -> Any | None:
        with self._conn() as c:
            return c.execute(sql, params).fetchone()

    def run(self, sql: str, params: tuple | dict = ()) -> int:
        """Run one statement (in its own transaction, unless one is open). Returns the number of rows changed."""
        with self.transaction() as c:
            return c.execute(sql, params).rowcount

    def setting(self, key: str) -> str | None:
        r = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return r["value"] if r else None

    def set_setting(self, key: str, value: str) -> None:
        self.run("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (key, value))

    def close(self) -> None:
        pass


class SqliteDatabase(Database):
    kind = "sqlite"
    duplicate_errors = (sqlite3.IntegrityError,)

    def __init__(self, path: Path):
        super().__init__()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.label = path.name
        self._lock = threading.RLock()
        # one connection shared by the server's threads; the lock keeps them from interleaving
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.conn.row_factory = sqlite3.Row
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=10000"):
            self.conn.execute(f"PRAGMA {pragma}")
        self._wrapped = Conn(self.conn, postgres=False)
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
    def _begin(self) -> Iterator[Conn]:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._wrapped
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    @contextmanager
    def _single(self) -> Iterator[Conn]:
        with self._lock:
            yield self._wrapped

    def close(self) -> None:
        with self._lock:
            self.conn.close()


class PostgresDatabase(Database):
    """Postgres through a small connection pool. Works with a transaction-mode pooler such as Supabase's
    (port 6543): no prepared statements are kept on the server, and no setting outlives a transaction."""

    kind = "postgres"
    shared = True

    def __init__(self, url: str, max_size: int | None = None):
        super().__init__()
        import psycopg  # only needed when Postgres is used
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self.psycopg = psycopg
        self.duplicate_errors = (psycopg.errors.IntegrityError,)
        raw_url, url = url, _normalise_url(url)
        host = _userinfo(url)[3].split("/")[0].split(":")[0]
        self.label = f"Postgres at {host}" if host else "Postgres"  # never the password
        self.path = None
        # try once first: a pool would keep retrying quietly and give up after 20 s with no reason
        try:
            psycopg.connect(url, connect_timeout=10, prepare_threshold=None).close()
        except psycopg.Error as e:
            raise DatabaseUnreachable(
                f"Can't connect to {self.label}: {_without_secrets(_without_secrets(str(e), raw_url), url)}") from None
        self.pool = ConnectionPool(
            url, min_size=0, max_size=max_size or int(os.environ.get("FORESIGHT_DB_POOL", "4")),
            kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
            check=ConnectionPool.check_connection, open=True, timeout=20)
        self._upgrade()

    def _version(self, raw) -> int:
        if raw.execute("SELECT to_regclass('schema_version') AS t").fetchone()["t"] is None:
            return 0
        return raw.execute("SELECT max(version) AS v FROM schema_version").fetchone()["v"] or 0

    def _upgrade(self) -> None:
        with self.pool.connection() as raw:
            if self._version(raw) >= len(PG_SCHEMA):
                return  # the usual case: every new server copy checks this once as it starts
            with raw.transaction():
                # two server copies starting at once must not both create the tables
                raw.execute("SELECT pg_advisory_xact_lock(461803)")
                raw.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
                raw.execute("ALTER TABLE schema_version ENABLE ROW LEVEL SECURITY")
                have = self._version(raw)
                for n, script in enumerate(PG_SCHEMA[have:], start=have + 1):
                    raw.execute(script)
                    raw.execute("INSERT INTO schema_version (version) VALUES (%s)", (n,))
                    log.info("%s is at schema version %d.", self.label, n)

    @contextmanager
    def _begin(self) -> Iterator[Conn]:
        with self.pool.connection() as raw, raw.transaction():
            yield Conn(raw, postgres=True)

    @contextmanager
    def _single(self) -> Iterator[Conn]:
        with self.pool.connection() as raw:
            yield Conn(raw, postgres=True)

    def close(self) -> None:
        self.pool.close()


def connect(data_dir: Path) -> Database:
    """Postgres when DATABASE_URL is set (a hosted deployment), otherwise the SQLite file in `data_dir`."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        db = PostgresDatabase(url)
    else:
        db = SqliteDatabase(data_dir / "foresight.db")
    log.info("Using %s.", db.label)
    return db


# ---------------------------------------------------------------- moving the old JSON files in
def import_files(db: Database, data_dir: Path) -> list[str]:
    """Copy what earlier versions saved as files (stores.json, users.json, links.json, state-*.json,
    audit.log, secret.key) into an empty database. Runs once; the files are left as they were."""
    if not data_dir.exists() or db.setting("imported_files") is not None:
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
            c.executemany("INSERT OR IGNORE INTO stores (id, name, start, created, dealer_id) VALUES (?, ?, ?, ?, ?)",
                          [(s["id"], s["name"], s.get("start", "sample"), now, "s01" if s["id"] == "s02" else s["id"])
                           for s in stores])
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
            c.executemany('INSERT INTO audit (at, store_id, "user", action, detail) VALUES (?, ?, ?, ?, ?)', rows)
            done.append("audit.log")
        key = data_dir / "secret.key"
        if key.exists() and key.read_text().strip():
            c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('secret_key', ?)", (key.read_text().strip(),))
            done.append("secret.key")
        c.execute("INSERT INTO settings (key, value) VALUES ('imported_files', ?)", (json.dumps(done),))
    if done:
        log.info("Moved %s into %s. The old files were left in place and are no longer used.",
                 ", ".join(done), db.label)
    return done
