"""The database (SQLite and Postgres): saving, history across days, all-or-nothing saves, two server copies
sharing one day, and moving the old JSON files in."""
import json

import pytest

from app.auth import UserStore, User, Links
from app.audit import AuditTrail
from app.db import SqliteDatabase, import_files
from app.lane import Lane
from app.main import stores
from app.models import EventIn


def day(db, store="t01"):
    return Lane(db=db, store_id=store, learned=stores._learned)


def test_a_day_is_saved_and_opened_again(db):
    lane = day(db)
    with lane.acting("Neha Rao", "neha", None, "manager"):
        lane.event(EventIn(kind="cancellation", job_id="ro-51013"))
    again = day(db)
    assert again.state()["plan"] == lane.state()["plan"]
    assert [e.text for e in again.log] == [e.text for e in lane.log]
    assert again.log[0].by == "Neha Rao"


def test_every_update_is_kept_for_every_day(db):
    lane = day(db)
    with lane.acting("Neha Rao", "neha", None, "manager"):
        lane.event(EventIn(kind="cancellation", job_id="ro-51013"))
    first_day = db.all("SELECT text FROM activity WHERE store_id = 't01' AND day_no = 1")
    with lane.acting("Neha Rao", "neha", None, "manager"):
        lane.load_sample()
    assert lane.day_no == 2
    assert len(db.all("SELECT text FROM activity WHERE store_id = 't01' AND day_no = 1")) == len(first_day)
    again = day(db)
    assert again.day_no == 2 and len(again.log) == len(lane.log), "the new day opens with only its own log"
    rows = db.all("SELECT * FROM activity WHERE store_id = 't01' AND job_ids LIKE '%ro-51013%'")
    assert rows, "what happened to a car can be looked up"


def test_a_save_is_all_or_nothing(db):
    lane = day(db)
    before = db.one("SELECT state FROM days WHERE store_id = 't01'")["state"]
    logged = len(db.all("SELECT id FROM activity"))
    # the day row is written first, then the log: make the log fail, and the day must not change either
    if db.kind == "sqlite":
        db.run("CREATE TRIGGER fail BEFORE INSERT ON activity BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    else:
        db.run("CREATE FUNCTION fail_insert() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'disk full'; END $$"
               " LANGUAGE plpgsql")
        db.run("CREATE TRIGGER fail BEFORE INSERT ON activity FOR EACH ROW EXECUTE FUNCTION fail_insert()")
    with pytest.raises(Exception, match="disk full"):
        with lane.acting("Neha Rao", "neha", None, "manager"):
            lane.event(EventIn(kind="cancellation", job_id="ro-51013"))
    assert db.one("SELECT state FROM days WHERE store_id = 't01'")["state"] == before
    assert len(db.all("SELECT id FROM activity")) == logged
    assert lane.world.jobs["ro-51013"].status != "cancelled", "the failed change was dropped from memory too"
    db.run("DROP TRIGGER fail" if db.kind == "sqlite" else "DROP TRIGGER fail ON activity")
    with lane.acting("Neha Rao", "neha", None, "manager"):
        lane.event(EventIn(kind="cancellation", job_id="ro-51013"))
    assert db.one("SELECT state FROM days WHERE store_id = 't01'")["state"] != before
    assert len(db.all("SELECT id FROM activity")) > logged


def test_emails_are_unique_whatever_the_case(db):
    users = UserStore(db)
    users.add(User(id="a", name="A", email="Ravi@Test.test", role="technician", store_id="t01"))
    with pytest.raises(ValueError):
        users.add(User(id="b", name="B", email="ravi@test.test", role="viewer", store_id="t01"))
    assert users.by_email("RAVI@test.test").id == "a"
    assert users.update("a", role="manager").role == "manager" and users.get("a").role == "manager"
    users.remove("a")
    assert users.get("a") is None


def test_links_and_audit_are_rows(db):
    links = Links(db)
    link, code = links.make("invite", "t01", "vikram", role="technician")
    assert links.find(code).id == link.id and links.pending("t01")[0].id == link.id
    links.use(link.id)
    assert links.find(code) is None and links.pending("t01") == []
    assert db.one("SELECT used FROM links WHERE id = ?", (link.id,))["used"] == 1, "used links stay as a record"
    trail = AuditTrail(db)
    trail.record("t01", "Vikram S", "signed in")
    assert trail.recent("t01")[0]["action"] == "signed in" and trail.recent("t02") == []


def test_old_json_files_are_moved_in_once(tmp_path):
    old = Lane(learned=stores._learned)
    with old.acting("Meena", "meena", "meena", "technician"):
        old.event(EventIn(kind="message", tech_id="meena", note="from the file"))
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "stores.json").write_text(json.dumps([{"id": "s01", "name": "Bengaluru North", "start": "sample"}]))
    (folder / "users.json").write_text(json.dumps([{"id": "neha", "name": "Neha Rao", "email": "neha@x.test",
                                                    "role": "manager", "store_id": "s01", "password_hash": "h"}]))
    (folder / "state-s01.json").write_text(json.dumps(old.snapshot()))
    (folder / "audit.log").write_text(json.dumps({"at": 1, "store": "s01", "user": "Neha Rao", "action": "signed in"})
                                      + "\nnot json\n")
    (folder / "secret.key").write_text("abc123")
    db = SqliteDatabase(folder / "foresight.db")
    try:
        moved = import_files(db, folder)
        assert set(moved) == {"stores.json", "users.json", "state-s01.json", "audit.log", "secret.key"}
        assert import_files(db, folder) == [], "only once"
        assert (folder / "users.json").exists(), "the old files are left alone"
        assert UserStore(db).get("neha").email == "neha@x.test"
        assert db.setting("secret_key") == "abc123", "people stay signed in"
        assert AuditTrail(db).recent("s01")[0]["user"] == "Neha Rao"
        lane = Lane(db=db, store_id="s01", learned=stores._learned)
        assert lane.state()["plan"] == old.state()["plan"]
        assert [e.text for e in lane.log] == [e.text for e in old.log]
        assert lane.notices[-1].text == "from the file"
    finally:
        db.close()


def test_two_server_copies_share_one_day(db):
    """As when hosted: two copies of the server, each with the day in memory, take turns changing it."""
    a, b = day(db), day(db)
    with a.acting("Neha Rao", "neha", None, "manager"):
        a.event(EventIn(kind="cancellation", job_id="ro-51013"))
    # b hasn't seen that change yet; its next change must build on it, not overwrite it
    with b.acting("Meena", "meena", "meena", "technician"):
        b.event(EventIn(kind="message", tech_id="meena", note="second copy"))
    c = day(db)
    assert c.world.jobs["ro-51013"].status == "cancelled", "the first copy's change survived"
    assert c.notices[-1].text == "second copy"
    assert c.rev == b.rev and c.rev > 1
    a.catch_up()  # a read: a notices it is behind and reads the day again
    assert a.rev == b.rev and a.notices[-1].text == "second copy"


def test_a_saved_change_is_announced_once(db):
    lane = day(db)
    heard = []
    lane.on_saved = lambda store, rev: heard.append((store, rev))
    with lane.acting("Neha Rao", "neha", None, "manager"):
        lane.event(EventIn(kind="cancellation", job_id="ro-51013"))
    assert heard == [("t01", lane.rev)]
    with pytest.raises(Exception):
        with lane.acting("Neha Rao", "neha", None, "manager"):
            lane.event(EventIn(kind="cancellation", job_id="no-such-car"))
    assert len(heard) == 1, "a failed change is not announced"
