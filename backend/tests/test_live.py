"""Technician reports, notifications for the people a change affects, and live updates."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


def signed_in(who: str) -> TestClient:
    c = TestClient(app)
    assert c.post(f"/api/auth/demo/{who}").status_code == 200
    return c


@pytest.fixture()
def neha():
    c = signed_in("neha")
    c.post("/api/day/sample")
    # automatic re-planning would move cars between bays; these tests want each car to stay put
    c.post("/api/settings", json={"autopilot": False})
    return c


@pytest.fixture()
def meena(neha):
    return signed_in("meena")


def notes(c: TestClient) -> dict:
    return c.get("/api/notifications").json()


def test_technician_report_notifies_managers_not_themselves(neha, meena):
    r = meena.post("/api/events", json={"kind": "part_needed", "job_id": "ro-51005", "part_name": "caliper",
                                        "part_vendor": "Metro Parts", "new_eta": 13})
    assert r.status_code == 200, r.text
    city = r.json()["jobs"]["ro-51005"]
    assert city["part"]["name"] == "strut kit and caliper" and city["part"]["eta"] == 13
    n = notes(neha)
    top = n["items"][0]
    assert top["title"] == "Meena: the City needs another part" and top["action"] == "acknowledge"
    assert "caliper from Metro Parts, due 1:00 PM" in top["text"] and not top["read"] and n["unread"] >= 1
    assert all(x["kind"] != "part_needed" for x in notes(meena)["items"])   # not told about her own report
    assert all(x["kind"] != "part_needed" for x in notes(signed_in("sana"))["items"])  # view-only: not a manager
    assert notes(signed_in("vikram"))["items"][0]["id"] == top["id"]          # admins are told too
    assert notes(signed_in("joel"))["items"] == []                            # another store hears nothing

    r = neha.post(f"/api/notifications/{top['id']}/handle", json={"resolution": "done"})
    assert r.status_code == 200
    answer = notes(meena)["items"][0]
    assert answer["kind"] == "answer" and answer["title"] == "Neha has seen your report about the City"
    again = neha.post(f"/api/notifications/{top['id']}/handle", json={"resolution": "done"})
    assert again.status_code == 400 and "already dealt with" in again.json()["detail"]
    assert meena.post(f"/api/notifications/{top['id']}/handle", json={"resolution": "done"}).status_code == 403

    assert neha.post("/api/notifications/read", json={}).json()["unread"] == 0


def test_extra_work_waits_for_the_customers_ok(neha, meena):
    r = meena.post("/api/events", json={"kind": "extra_work", "job_id": "ro-51004", "note": "Rotors are worn",
                                        "extra_hours": 0.5})
    assert r.status_code == 200 and r.json()["jobs"]["ro-51004"]["extra_hours"] == 0  # nothing added yet
    ask = notes(neha)["items"][0]
    assert ask["action"] == "approve_extra" and "Ask Mrs. Rao" in ask["text"]
    s = neha.post(f"/api/notifications/{ask['id']}/handle", json={"resolution": "approved"}).json()["state"]
    assert s["jobs"]["ro-51004"]["extra_hours"] == 0.5
    reply = notes(meena)["items"][0]
    assert reply["title"] == "Neha: the customer said yes to the extra work on the Creta"
    # a manager who already has the customer's OK just adds the time
    bad = neha.post("/api/events", json={"kind": "extra_work", "job_id": "ro-51004", "note": "x", "extra_hours": 0.5})
    assert bad.status_code == 400 and "needs more time" in bad.json()["detail"]


def test_start_and_finish_a_car(neha, meena):
    r = meena.post("/api/events", json={"kind": "job_start", "job_id": "ro-51004"})
    assert r.status_code == 400 and "waiting for its brake pads" in r.json()["detail"]
    meena.post("/api/events", json={"kind": "part_arrived", "job_id": "ro-51004"})
    s = meena.post("/api/events", json={"kind": "job_start", "job_id": "ro-51004"}).json()
    assert s["jobs"]["ro-51004"]["status"] == "in_progress"
    assert s["plan"]["meena"][0] == "ro-51004"
    r = meena.post("/api/events", json={"kind": "job_start", "job_id": "ro-51005"})
    assert r.status_code == 400 and "Mark the Creta as finished first" in r.json()["detail"]

    # a part found to be needed mid-job keeps the car on the lift until it comes
    s = meena.post("/api/events", json={"kind": "part_needed", "job_id": "ro-51004", "part_name": "caliper",
                                        "part_vendor": "OEM Central", "new_eta": 14}).json()
    assert s["forecast"]["jobs"]["ro-51004"]["p50"] >= 14

    s = meena.post("/api/events", json={"kind": "job_done", "job_id": "ro-51004"}).json()
    assert s["jobs"]["ro-51004"]["status"] == "done"
    titles = [x["title"] for x in notes(neha)["items"]]
    assert "Meena finished the Creta" in titles and "Meena started the Creta" in titles


def test_technicians_only_report_on_their_own_bay(neha, meena):
    r = meena.post("/api/events", json={"kind": "part_needed", "job_id": "ro-51006", "part_name": "filter", "new_eta": 12})
    # Arjun's car was never Meena's, so the refusal doesn't say whose it is or what it is
    assert r.status_code == 403 and r.json()["detail"] == "You can only report problems on cars in your own bay."
    mine = meena.get("/api/state").json()["plan"]["meena"][-1]
    neha.post("/api/moves", json={"job_id": mine, "tech_id": "arjun"})
    r = meena.post("/api/events", json={"kind": "job_overrun", "job_id": mine, "extra_hours": 0.5})
    assert r.status_code == 403 and "Arjun's bay" in r.json()["detail"], "a car that was hers: she was told where it went"
    assert meena.post("/api/events", json={"kind": "tech_leaves", "tech_id": "arjun", "at": 15}).status_code == 403
    assert meena.post("/api/events", json={"kind": "walk_in", "walk_in": {}}).status_code in (403, 422)
    s = meena.post("/api/events", json={"kind": "tech_leaves", "tech_id": "meena", "at": 15}).json()
    assert next(t for t in s["technicians"] if t["id"] == "meena")["shift_end"] == 15
    assert notes(neha)["items"][0]["title"] == "Meena has to leave at 3:00 PM"
    r = meena.post("/api/events", json={"kind": "message", "note": "Lift 2 is making a noise"})
    assert r.status_code == 200 and notes(neha)["items"][0]["text"] == "Lift 2 is making a noise"


def test_changes_by_others_reach_the_technician(neha, meena):
    neha.post("/api/moves", json={"job_id": "ro-51006", "tech_id": "meena"})
    moved = notes(meena)["items"][0]
    assert moved["title"] == "Neha changed your bay" and "The Swift moved to your bay from Bay 3" in moved["text"]
    neha.post("/api/events", json={"kind": "part_arrived", "job_id": "ro-51004"})
    assert notes(meena)["items"][0]["title"] == "Neha: the Creta's part arrived"
    neha.post("/api/events", json={"kind": "message", "tech_id": "meena", "note": "Please come to the desk"})
    assert notes(meena)["items"][0]["text"] == "Please come to the desk"
    bad = neha.post("/api/events", json={"kind": "message", "note": "to nobody"})
    assert bad.status_code == 400 and "who the message is for" in bad.json()["detail"]


def test_the_version_moves_with_every_change(neha, meena):
    v0 = neha.get("/api/state").json()["version"]
    neha.get("/api/notifications")
    assert neha.get("/api/state").json()["version"] == v0  # reading changes nothing
    v1 = meena.post("/api/events", json={"kind": "message", "note": "hello"}).json()["version"]
    assert v1 != v0


def test_notifications_survive_a_restart(neha, meena):
    from app.lane import Lane
    from app.main import stores
    meena.post("/api/events", json={"kind": "message", "note": "kept"})
    neha.post("/api/notifications/read", json={})
    lane = stores.lane("s01")
    again = Lane(db=lane.db, store_id="s01", learned=lane.learned)
    assert again.notices[-1].text == "kept"
    assert "neha" in again.notices[-1].read_by, "marking read is saved too"


def test_a_technician_hears_when_their_own_report_reshapes_their_bay(neha, meena):
    neha.post("/api/settings", json={"autopilot": True})
    before = set(neha.get("/api/state").json()["plan"]["meena"])
    s = meena.post("/api/events", json={"kind": "part_needed", "job_id": "ro-51004", "part_name": "caliper",
                                        "part_vendor": "QuickSpares", "new_eta": 15}).json()
    after = set(s["plan"]["meena"])
    mine = [n for n in notes(meena)["items"] if n["kind"] == "queue"]
    if before != after:   # Foresight moved cars in or out of her bay because of her report
        assert mine and mine[0]["title"] == "Foresight re-planned your bay"
    else:
        assert not mine


# ---------------------------------------------------------------- how screens hear about changes
def test_how_screens_listen_is_picked_from_the_settings():
    from app.live import Live
    assert Live(b"k", {}).mode == "sse", "one server that stays running: an open connection per screen"
    assert Live(b"k", {"VERCEL": "1"}).mode == "poll", "hosted without Supabase: screens check every few seconds"
    hosted = Live(b"k", {"VERCEL": "1", "SUPABASE_URL": "https://abc.supabase.co/", "SUPABASE_ANON_KEY": "pub"})
    cfg = hosted.config("s01")
    assert cfg["mode"] == "supabase" and cfg["url"] == "https://abc.supabase.co" and cfg["key"] == "pub"
    assert cfg["channel"] == hosted.channel("s01") != hosted.channel("s02")
    assert "s01" not in cfg["channel"] and Live(b"other", {}).channel("s01") != cfg["channel"], \
        "the channel can't be guessed without the server's secret key"
    assert Live(b"k", {"FORESIGHT_LIVE": "supabase"}).mode == "poll", "asked for Supabase without its settings"


def test_a_saved_change_is_sent_to_supabase(monkeypatch, neha, meena):
    import httpx
    from app import main
    from app.live import Live
    sent = []

    def broadcast(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(202)

    hosted = Live(b"k", {"SUPABASE_URL": "https://abc.supabase.co", "SUPABASE_ANON_KEY": "pub",
                         "SUPABASE_SECRET_KEY": "sb_secret"}, httpx.Client(transport=httpx.MockTransport(broadcast)))
    monkeypatch.setattr(main, "live", hosted)
    meena.post("/api/events", json={"kind": "message", "note": "hello"})
    assert len(sent) == 1
    r = sent[0]
    assert str(r.url) == "https://abc.supabase.co/realtime/v1/api/broadcast"
    assert r.headers["apikey"] == "sb_secret"
    import json
    msg = json.loads(r.content)["messages"][0]
    assert msg == {"topic": hosted.channel("s01"), "event": "changed", "payload": {"what": "day"}, "private": False}
    assert "hello" not in r.content.decode(), "only that something changed, never what"
    assert neha.get("/api/live").json()["channel"] == hosted.channel("s01")
    assert signed_in("joel").get("/api/live").json()["channel"] == hosted.channel("s02")

    # Supabase being down never stops a change
    monkeypatch.setattr(main, "live", Live(b"k", {"SUPABASE_URL": "https://abc.supabase.co", "SUPABASE_ANON_KEY": "pub"},
                                           httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))))
    assert meena.post("/api/events", json={"kind": "message", "note": "still saved"}).status_code == 200


def test_pulse_says_what_changed(neha, meena):
    p = neha.get("/api/pulse").json()
    assert p["version"] == neha.get("/api/state").json()["version"] and p["account"] == "s01|manager|"
    meena.post("/api/events", json={"kind": "message", "note": "hello"})
    q = neha.get("/api/pulse").json()
    assert q["version"] != p["version"] and q["unread"] == p["unread"] + 1
    assert signed_in("meena").get("/api/pulse").json()["account"] == "s01|technician|meena"
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/pulse").status_code == 401
