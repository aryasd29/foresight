import os
import tempfile
import uuid

import pytest

# Tests must never read or overwrite a real saved day, and never call a real model.
os.environ["FORESIGHT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["FORESIGHT_DEMO_LOGIN"] = "1"
os.environ["FORESIGHT_DEMO_PASSWORD"] = "test-password-123"
os.environ["FORESIGHT_ADMIN_PASSWORD"] = ""  # one-click sign-in for the demo admin; test_accounts.py locks it
os.environ["FORESIGHT_SECRET_KEY"] = "test-secret"
os.environ["FORESIGHT_AI_PROVIDER"] = "none"
os.environ["FORESIGHT_SIGNUPS_PER_HOUR"] = os.environ["FORESIGHT_QUESTIONS_PER_10_MIN"] = "1000"  # test_limits.py lowers these
for k in ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY"):
    os.environ.pop(k, None)

# A throwaway Postgres for the tests that run on both databases, when `pgserver` is installed
# (pip install pgserver). With FORESIGHT_TEST_POSTGRES=1 the whole app runs on it too, as it does when hosted.
_pg = None


def _postgres_admin_url() -> str | None:
    global _pg
    if _pg is None:
        try:
            import pgserver
        except ImportError:
            _pg = False
            return None
        _pg = pgserver.get_server(tempfile.mkdtemp(prefix="fs-pg-"), cleanup_mode="stop")
    return _pg.get_uri() if _pg else None


def fresh_postgres() -> str | None:
    """A new, empty Postgres database; returns its URL."""
    admin = _postgres_admin_url()
    if admin is None:
        return None
    import psycopg
    name = "t_" + uuid.uuid4().hex[:12]
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
    return admin.replace("/postgres?", f"/{name}?")


if os.environ.get("FORESIGHT_TEST_POSTGRES") == "1":
    url = fresh_postgres()
    if url is None:
        raise RuntimeError("FORESIGHT_TEST_POSTGRES=1 needs pgserver: pip install pgserver")
    os.environ["DATABASE_URL"] = url


@pytest.fixture(params=["sqlite", "postgres"])
def db(request, tmp_path):
    """The same test on SQLite and on Postgres."""
    from app.db import PostgresDatabase, SqliteDatabase
    if request.param == "sqlite":
        d = SqliteDatabase(tmp_path / "foresight.db")
    else:
        url = fresh_postgres()
        if url is None:
            pytest.skip("pgserver isn't installed, so there is no Postgres to test on")
        d = PostgresDatabase(url, max_size=2)
    yield d
    d.close()
