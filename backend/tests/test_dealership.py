"""The admin is the dealership: one admin runs all of its workshops, and dealerships never see each other.

Which workshop an admin has open belongs to the screen (the X-Workshop header), not to the account, so two laptops
signed in as the same admin can look at different workshops."""
import itertools
import json
import threading

import pytest
from fastapi.testclient import TestClient

from app import assistant as ai
from app import db as database
from app.assistant.config import AISettings
from app.assistant.providers import ModelTurn, ToolCall
from app.main import app, auth, stores
from app.stores import Stores

_n = itertools.count()


def fresh(what: str) -> str:
    return f"{what} {next(_n)}"


def demo(who: str, at: str | None = None) -> TestClient:
    c = TestClient(app, headers={"X-Workshop": at} if at else {})
    r = c.post(f"/api/auth/demo/{who}")
    assert r.status_code == 200, r.text
    return c


def new_dealership(name: str | None = None) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/signup", json={"name": "Asha K", "email": f"owner{next(_n)}@else.in", "password": "garage-2026",
                                         "workshop": name or fresh("Elsewhere")})
    assert r.status_code == 200, r.text
    return c


def hire(admin: TestClient, role: str, tech_id: str | None = None) -> tuple[TestClient, dict]:
    """Someone who joins the workshop this admin has open, through an invite."""
    inv = admin.post("/api/invites", json={"role": role, "tech_id": tech_id})
    assert inv.status_code == 200, inv.text
    c = TestClient(app)
    r = c.post("/api/auth/join", json={"code": inv.json()["path"].split("/")[-1], "name": "New Person",
                                       "email": f"staff{next(_n)}@else.in", "password": "first-pass-1"})
    assert r.status_code == 200, r.text
    return c, r.json()["user"]


def at(admin: TestClient, workshop: str) -> TestClient:
    """The same admin on another screen, with another workshop open."""
    c = TestClient(app, headers={"X-Workshop": workshop})
    c.cookies = admin.cookies
    return c


# ------------------------------------------------------------------ one admin, every workshop
def test_the_admin_sees_every_workshop_and_nobody_else_does():
    me = demo("vikram").get("/api/auth/me").json()
    assert {"Bengaluru North", "Whitefield"} <= {w["name"] for w in me["workshops"]}
    rows = {w["id"]: w for w in demo("vikram").get("/api/workshops").json()}
    assert rows["s01"]["managers"] == ["Neha Rao"] and "Joel D" in rows["s02"]["managers"]
    assert rows["s01"]["bays"] == len(stores.lane("s01").world.techs) and {"cars", "at_risk", "p_all_on_time", "clock", "day_kind"} <= set(rows["s01"])
    for who in ("neha", "meena", "sana", "joel"):
        c = demo(who)
        assert c.get("/api/auth/me").json()["workshops"] == []
        assert c.get("/api/workshops").status_code == 403
        assert c.post("/api/workshops", json={"name": fresh("Mine")}).status_code == 403
        assert c.delete("/api/workshops/s02").status_code == 403


def test_a_change_lands_in_the_workshop_the_screen_shows():
    north, white = demo("vikram"), demo("vikram", at="s02")
    stores.lane("s02").load_empty()
    before = north.get("/api/state").json()
    assert white.get("/api/auth/me").json()["store"]["name"] == "Whitefield"
    r = white.post("/api/bookings", json={"car": "Ignis W", "customer": "Ravi", "type": "oil",
                                          "appointment": 9, "promised": 12})
    assert r.status_code == 200, r.text
    assert [j["car"] for j in white.get("/api/state").json()["jobs"].values()] == ["Ignis W"]
    assert [j["car"] for j in demo("joel").get("/api/state").json()["jobs"].values()] == ["Ignis W"]  # its manager sees it
    after = north.get("/api/state").json()  # the other laptop, signed in as the same admin, hasn't moved
    assert after["jobs"].keys() == before["jobs"].keys() and after["version"] == before["version"]
    assert north.get("/api/auth/me").json()["store"]["name"] == "Bengaluru North"
    assert any(a["action"] == "signed in" for a in north.get("/api/audit").json())
    stores.lane("s02").load_empty()


def test_live_updates_and_the_bell_follow_the_open_workshop():
    north, white = demo("vikram"), demo("vikram", at="s02")
    assert north.get("/api/pulse").json()["account"].startswith("s01|")
    assert white.get("/api/pulse").json()["account"].startswith("s02|")
    # the live connection can't send a header, so it names the workshop in the address
    assert north.get("/api/pulse?workshop=s02").json()["account"].startswith("s02|")
    assert north.get("/api/pulse").json()["version"] == stores.lane("s01").version
    assert white.get("/api/pulse").json()["version"] == stores.lane("s02").version


def test_an_assistant_proposal_stays_in_its_own_workshop():
    user = auth.users.get("vikram")
    from app.main import assistant
    a = assistant.actions.create(user, next(iter(assistant.actions._exec)), {}, "A change at Bengaluru North")
    white = demo("vikram", at="s02")
    assert white.post(f"/api/assistant/actions/{a.id}/confirm").status_code == 404
    chat = demo("vikram").post("/api/chat", json={"message": "hello"}).json()["conversation_id"]
    assert white.post("/api/chat", json={"message": "hello", "conversation_id": chat}).json()["conversation_id"] != chat


class Model:
    """A scripted language model: no network, and it keeps what it was sent."""
    name = model = "fake"

    def __init__(self, *steps):
        self.steps, self.calls = list(steps), []

    def chat(self, messages, tools, deadline=None):
        self.calls.append((json.loads(json.dumps(messages)), {t["function"]["name"] for t in tools}))
        return self.steps.pop(0)


def test_the_assistant_never_gives_one_workshops_numbers_as_anothers(monkeypatch):
    from app import main
    stores.lane("s01").load_sample()
    stores.lane("s02").load_empty()
    look = lambda name: ModelTurn(None, [ToolCall(f"c_{name}", name, {})])  # noqa: E731
    m = Model(look("get_lane_overview"), look("get_dealership_overview"), ModelTurn("done"), ModelTurn("hi"), ModelTurn("hi"))
    monkeypatch.setattr(main, "assistant", ai.create(AISettings(api_key="x"), m))
    white = demo("vikram", at="s02")
    assert white.post("/api/chat", json={"message": "How many cars are at risk at Bengaluru North?"}).json()["reply"] == "done"
    system = m.calls[0][0][0]["content"]
    assert "This screen has Whitefield open" in system and "The dealership also has: Bengaluru North" in system
    open_one, both = [json.loads(x["content"]) for x in m.calls[2][0] if x["role"] == "tool"]
    assert open_one["workshop"] == "Whitefield" and open_one["cars_scheduled"] == 0  # every fact says where it is from
    rows = {w["workshop"]: w for w in both["workshops"]}
    north = stores.lane("s01").overview()
    assert rows["Bengaluru North"]["cars_at_risk_25pct_plus"] == north["at_risk"] > 0
    assert rows["Bengaluru North"]["cars_today"] == north["cars"] and rows["Whitefield"]["open_on_this_screen"] is True
    # nobody else is offered it, or told there are other workshops
    for who in ("neha", "meena"):
        demo(who).post("/api/chat", json={"message": "hi"})
        messages, tools = m.calls[-1]
        assert "get_dealership_overview" not in tools and "Whitefield" not in messages[0]["content"]


def test_one_workshops_staff_are_told_when_they_name_another(monkeypatch):
    from app import main
    look = ModelTurn(None, [ToolCall("c", "get_lane_overview", {})])
    sneaky = ModelTurn(None, [ToolCall("d", "get_dealership_overview", {})])
    m = Model(look, sneaky, ModelTurn("ok"), look, ModelTurn("ok"))
    monkeypatch.setattr(main, "assistant", ai.create(AISettings(api_key="x"), m))
    demo("joel").post("/api/chat", json={"message": "How many cars are at risk at bengaluru north?"})
    system = m.calls[0][0][0]["content"]
    assert "your tools see only Whitefield" in system and "names Bengaluru North, which is another workshop" in system
    own, refused = [json.loads(x["content"]) for x in m.calls[2][0] if x["role"] == "tool"]
    assert own["workshop"] == "Whitefield" and "not allowed" in refused["error"]
    demo("meena").post("/api/chat", json={"message": "How is Whitefield doing?"})
    assert json.loads(m.calls[-1][0][-1]["content"])["workshop"] == "Bengaluru North"
    assert "names Whitefield, which is another workshop" in m.calls[-1][0][0]["content"]


def test_the_built_in_answers_know_the_workshops_apart():
    stores.lane("s01").load_sample()
    stores.lane("s02").load_empty()
    ask = lambda c, q: c.post("/api/chat", json={"message": q}).json()["reply"]  # noqa: E731
    white, at_risk = demo("vikram", at="s02"), stores.lane("s01").overview()["at_risk"]
    said = ask(white, "How many cars are at risk at Bengaluru North?")
    assert f"**Bengaluru North**: **{at_risk}** of" in said and "Whitefield open" in said and "**Whitefield**" not in said
    both = ask(white, "Compare my workshops")
    assert "**Bengaluru North**" in both and "**Whitefield**: no cars booked" in both
    assert "Bengaluru North" not in ask(white, "Which cars are at risk?")  # about the open one, as before
    # someone who works in one workshop is told so, instead of getting its numbers under the other one's name
    for who, other, own in (("joel", "Bengaluru North", "Whitefield"), ("neha", "Whitefield", "Bengaluru North"),
                            ("meena", "Whitefield", "Bengaluru North"), ("sana", "Whitefield", "Bengaluru North")):
        said = ask(demo(who), f"How many cars are at risk at {other}?")
        assert f"only see {own}" in said and f"can't tell you about {other}" in said


def test_comparing_workshops_never_holds_the_open_one(monkeypatch):
    """Two admins asking from different workshops at the same moment would otherwise wait for each other for ever."""
    from app.lane import Lane
    lane, free = Lane(learned=stores._learned), []

    def overview():
        t = threading.Thread(target=lambda: free.append(lane.lock.acquire(timeout=1) and not lane.lock.release()))
        t.start()
        t.join()
        return []
    a = ai.create(AISettings(api_key="x"), Model(ModelTurn(None, [ToolCall("c", "get_dealership_overview", {})]), ModelTurn("ok")))
    a.chat(auth.users.get("vikram"), lane, "Here", "and the others?", None, ai.Dealership("Here", ["There"], overview))
    assert free == [True]


def test_everyone_else_stays_in_their_own_workshop_whatever_they_ask_for():
    for who, name in (("neha", "Bengaluru North"), ("meena", "Bengaluru North"), ("sana", "Bengaluru North")):
        c = demo(who, at="s02")
        assert c.get("/api/auth/me").json()["store"]["name"] == name
        assert c.get("/api/pulse?workshop=s02").json()["account"].startswith("s01|")
    joel = demo("joel", at="s01")
    assert joel.get("/api/auth/me").json()["store"]["name"] == "Whitefield"
    assert joel.get("/api/state").json()["version"] == stores.lane("s02").version


# ------------------------------------------------------------------ dealerships are separate
def test_one_dealership_never_reaches_another():
    other = new_dealership()
    mine = other.get("/api/auth/me").json()
    sid, boss = mine["store"]["id"], mine["user"]["id"]
    _, staff = hire(other, "manager")
    vikram = demo("vikram")
    assert [w["id"] for w in mine["workshops"]] == [sid]
    assert sid not in {w["id"] for w in vikram.get("/api/workshops").json()}
    assert not {boss, staff["id"]} & {u["id"] for s in ("s01", "s02") for u in demo("vikram", at=s).get("/api/users").json()}
    for intruder, target, people in ((vikram, sid, (boss, staff["id"])), (other, "s01", ("neha", "vikram", "joel")),
                                     (other, "s02", ("joel",))):
        there = at(intruder, target)
        for path in ("/api/state", "/api/users", "/api/audit", "/api/invites", "/api/notifications", "/api/live", "/api/pulse",
                     "/api/learned", "/api/workshops", "/api/jobs/j1/explain"):
            assert there.get(path).status_code == 410, path
            assert intruder.get(f"{path}?workshop={target}").status_code == 410, path
        assert there.post("/api/day/empty").status_code == 410
        assert there.post("/api/chat", json={"message": "hi"}).status_code == 410
        assert there.patch("/api/store", json={"name": "Taken over"}).status_code == 410
        assert there.get("/api/auth/me").json()["store"]["id"] != target  # the page opens on their own workshop instead
        assert intruder.delete(f"/api/workshops/{target}").status_code == 404
        for uid in people:
            assert intruder.patch(f"/api/users/{uid}", json={"role": "viewer"}).status_code == 404
            assert intruder.post(f"/api/users/{uid}/reset-link").status_code == 404
            assert intruder.delete(f"/api/users/{uid}").status_code == 404
    # nor can anyone be sent to another dealership's workshop
    assert other.patch(f"/api/users/{staff['id']}", json={"store_id": "s01"}).status_code == 404
    assert vikram.patch("/api/users/neha", json={"store_id": sid}).status_code == 404
    assert auth.users.get("neha").store_id == "s01" and auth.users.get(staff["id"]).store_id == sid
    # an invite of theirs can't be cancelled from outside
    inv = other.post("/api/invites", json={"role": "viewer"}).json()
    assert vikram.delete(f"/api/invites/{inv['id']}").status_code == 404


# ------------------------------------------------------------------ adding, staffing and closing a workshop
def test_add_a_workshop_staff_it_and_close_it():
    admin = new_dealership()
    first = admin.get("/api/auth/me").json()["store"]["id"]
    name = fresh("Second Site")
    made = admin.post("/api/workshops", json={"name": f" {name} ", "start": "empty"})
    assert made.status_code == 200 and made.json()["name"] == name and made.json()["demo"] is False
    sid = made.json()["id"]
    assert [w["id"] for w in admin.get("/api/auth/me").json()["workshops"]] == [first, sid]
    same = admin.post("/api/workshops", json={"name": name.upper()})
    assert same.status_code == 400 and "already has that name" in same.json()["detail"]
    assert admin.post("/api/workshops", json={"name": "   "}).status_code in (400, 422)

    there = at(admin, sid)
    assert there.get("/api/state").json()["jobs"] == {} and there.get("/api/state").json()["day_kind"] == "empty"
    boss, _ = hire(there, "manager")
    tech, _ = hire(there, "technician", "kiran")
    assert boss.get("/api/auth/me").json()["store"]["name"] == name
    assert tech.get("/api/auth/me").json()["user"]["tech_id"] == "kiran"
    row = {w["id"]: w for w in admin.get("/api/workshops").json()}[sid]
    assert row["managers"] == ["New Person"] and row["technicians"] == 1 and row["people"] == 2
    people = there.get("/api/users").json()
    assert sorted(u["role"] for u in people) == ["admin", "manager", "technician"]  # the admin shows in every workshop
    assert [u["role"] for u in admin.get("/api/users").json()] == ["admin"]

    busy = admin.delete(f"/api/workshops/{sid}")
    assert busy.status_code == 400 and "still work there" in busy.json()["detail"]
    for u in people:
        if u["role"] != "admin":
            assert admin.delete(f"/api/users/{u['id']}").status_code == 200  # from any of the admin's screens
    assert boss.get("/api/state").status_code == 401
    unused = there.post("/api/invites", json={"role": "viewer"}).json()["path"].split("/")[-1]
    assert admin.delete(f"/api/workshops/{sid}").status_code == 200
    assert TestClient(app).get(f"/api/auth/link/{unused}").status_code == 404  # its invites stop working
    assert there.get("/api/state").status_code == 410
    assert there.get("/api/auth/me").json()["store"]["id"] == first
    only = admin.delete(f"/api/workshops/{first}")
    assert only.status_code == 400 and "only workshop" in only.json()["detail"]
    # the name is free again, but the id never comes back: a later workshop must not inherit this one's records
    again = admin.post("/api/workshops", json={"name": name}).json()
    assert again["id"] != sid and new_dealership().get("/api/auth/me").json()["store"]["id"] not in (sid, first)
    assert not any(a["action"] == "joined with invite" for a in at(admin, again["id"]).get("/api/audit").json())


def test_closing_the_first_workshop_keeps_its_admin():
    admin = new_dealership()
    me = admin.get("/api/auth/me").json()
    sid = admin.post("/api/workshops", json={"name": fresh("Kept")}).json()["id"]
    assert admin.delete(f"/api/workshops/{me['store']['id']}").status_code == 200
    now = admin.get("/api/auth/me").json()
    assert now["store"]["id"] == sid and [w["id"] for w in now["workshops"]] == [sid]
    assert admin.get("/api/state").status_code == 200


def test_the_demo_workshops_stay():
    vikram = demo("vikram")
    assert vikram.delete("/api/workshops/s02").status_code == 403
    assert demo("vikram", at="s02").patch("/api/store", json={"name": "Elsewhere"}).status_code == 403


# ------------------------------------------------------------------ who works where
def test_moving_people_between_workshops():
    admin = new_dealership()
    first = admin.get("/api/auth/me").json()["store"]["id"]
    second = admin.post("/api/workshops", json={"name": fresh("Moves")}).json()["id"]
    tech, t = hire(admin, "technician", "kiran")
    moved = admin.patch(f"/api/users/{t['id']}", json={"store_id": second}).json()
    assert moved["store_id"] == second and moved["role"] == "technician"
    assert moved["tech_id"] is None  # a bay belongs to a workshop, so they need a new one
    assert tech.get("/api/state").json()["jobs"] == {}
    there = at(admin, second)
    assert there.patch(f"/api/users/{t['id']}", json={"tech_id": "nobody"}).status_code == 400
    assert there.patch(f"/api/users/{t['id']}", json={"tech_id": "meena"}).json()["tech_id"] == "meena"
    # both workshops' records say so, in words
    for c in (admin, there):
        assert any("moved from" in a["detail"] and "Technician" in a["detail"] for a in c.get("/api/audit").json())
    # no bay once they aren't a technician
    assert there.patch(f"/api/users/{t['id']}", json={"role": "manager"}).json()["tech_id"] is None
    assert tech.get("/api/auth/me").json()["store"]["id"] == second
    assert first != second


def test_becoming_and_stopping_being_an_admin():
    admin = new_dealership()
    second = admin.post("/api/workshops", json={"name": fresh("Both")}).json()["id"]
    boss, b = hire(admin, "manager")
    assert at(boss, second).get("/api/auth/me").json()["store"]["id"] != second
    assert admin.patch(f"/api/users/{b['id']}", json={"role": "admin"}).status_code == 200
    assert at(boss, second).get("/api/auth/me").json()["store"]["id"] == second  # now covers every workshop
    # made a manager again by an admin looking at the second workshop: that is where they work now, and only there
    assert at(admin, second).patch(f"/api/users/{b['id']}", json={"role": "manager"}).json()["store_id"] == second
    assert boss.get("/api/auth/me").json()["store"]["id"] == second
    assert boss.get("/api/workshops").status_code == 403


def test_an_admin_invite_shows_and_cancels_from_any_workshop():
    admin = new_dealership()
    second = admin.post("/api/workshops", json={"name": fresh("Invites")}).json()["id"]
    there = at(admin, second)
    boss = admin.post("/api/invites", json={"role": "admin"}).json()["id"]
    viewer = admin.post("/api/invites", json={"role": "viewer"}).json()["id"]
    assert [i["id"] for i in there.get("/api/invites").json()] == [boss]
    assert {i["id"] for i in admin.get("/api/invites").json()} == {boss, viewer}
    assert there.delete(f"/api/invites/{boss}").status_code == 200
    assert [i["id"] for i in admin.get("/api/invites").json()] == [viewer]


def test_changing_your_password_keeps_the_workshop_you_have_open():
    admin = new_dealership()
    second = admin.post("/api/workshops", json={"name": fresh("Password")}).json()["id"]
    r = at(admin, second).post("/api/auth/password", json={"current": "garage-2026", "new": "brand-new-9"})
    assert r.status_code == 200 and r.json()["store"]["id"] == second


# ------------------------------------------------------------------ databases from before dealerships
@pytest.mark.parametrize("kind", ["sqlite", "postgres"])
def test_an_existing_database_is_grouped_safely(kind, tmp_path, monkeypatch):
    from conftest import fresh_postgres
    url = fresh_postgres() if kind == "postgres" else None
    if kind == "postgres" and url is None:
        pytest.skip("pgserver is not installed")

    def connect():
        return database.PostgresDatabase(url) if url else database.SqliteDatabase(tmp_path / "old.db")

    with monkeypatch.context() as m:  # the tables as they were before this change
        m.setattr(database, "SCHEMA", database.SCHEMA[:3])
        m.setattr(database, "PG_SCHEMA", database.PG_SCHEMA[:1])
        old = connect()
        for i, (sid, name) in enumerate([("s01", "Bengaluru North"), ("s02", "Whitefield"), ("w001", "Bannerghatta"), ("w002", "Hosur")]):
            old.run("INSERT INTO stores (id, name, start, created) VALUES (?, ?, 'sample', ?)", (sid, name, float(i)))
        old.close()
    new = connect()
    s = Stores(new)
    assert [w["id"] for w in s.workshops("s01")] == [w["id"] for w in s.workshops("s02")] == ["s01", "s02"]
    assert [w["id"] for w in s.workshops("w001")] == ["w001"] and [w["id"] for w in s.workshops("w002")] == ["w002"]
    assert s.together("s01", "s02") and not s.together("s01", "w001") and not s.together("w001", "w002")
    # rows an older copy of the server writes while the new one goes live are dealerships of their own too
    for sid in ("w003", "w004"):
        new.run("INSERT INTO stores (id, name, start, created) VALUES (?, ?, 'sample', 9)", (sid, sid))
    assert [w["id"] for w in s.workshops("w003")] == ["w003"] and not s.together("w003", "w004")
    beside = s.create("Third", beside="w003")
    assert [w["id"] for w in s.workshops("w003")] == ["w003", beside]
    new.close()


def test_files_from_the_first_version_are_one_dealership(db, tmp_path):
    (tmp_path / "stores.json").write_text(json.dumps([{"id": "s01", "name": "Bengaluru North"}, {"id": "s02", "name": "Whitefield"}]))
    database.import_files(db, tmp_path)
    assert [w["id"] for w in Stores(db).workshops("s02")] == ["s01", "s02"]
