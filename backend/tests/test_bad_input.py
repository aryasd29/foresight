"""Input that could not be saved or worked with is refused with a clear message, and the day stays as it was."""
import pytest
from fastapi.testclient import TestClient

from app.csvio import CsvError, read_bookings, read_technicians
from app.lane import Lane, LaneError
from app.main import app

HEADER = "ro_number,car,customer,job_type,appointment,promised,technician_id,part_name,part_supplier,part_eta,sister_store_has_part\n"
JSON = {"content-type": "application/json"}


@pytest.fixture()
def neha():
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/auth/demo/neha").status_code == 200
    assert c.post("/api/day/sample").status_code == 200
    return c


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "-5", "99", "1e300"])
def test_impossible_times_are_refused_and_the_day_still_opens(neha, value):
    before = neha.get("/api/state").json()
    booking = '{"car": "Kwid", "customer": "Ms. Rai", "type": "oil", "appointment": %s, "promised": %s, "part_name": "filter", "part_eta": %s}'
    tries = [
        ("POST", "/api/clock", '{"to": %s}' % value),
        ("POST", "/api/whatif", '{"tech_id": "ravi", "leave_at": %s}' % value),
        ("POST", "/api/bookings", booking % (value, 15, 10)),
        ("POST", "/api/bookings", booking % (12, value, 10)),
        ("POST", "/api/bookings", booking % (12, 15, value)),
        ("POST", "/api/technicians", '{"name": "Farah", "bay": "Bay 6", "shift_start": %s}' % value),
        ("PATCH", "/api/technicians/ravi", '{"shift_end": %s}' % value),
        ("POST", "/api/events", '{"kind": "part_needed", "job_id": "ro-51002", "part_name": "filter", "new_eta": %s}' % value),
        ("POST", "/api/events", '{"kind": "job_overrun", "job_id": "ro-51002", "extra_hours": %s}' % value),
        ("POST", "/api/events", '{"kind": "tech_leaves", "tech_id": "ravi", "at": %s}' % value),
    ]
    for method, path, body in tries:
        r = neha.request(method, path, content=body, headers=JSON)
        assert r.status_code in (400, 422), (path, body, r.status_code)
        assert isinstance(r.json()["detail"], str) and r.json()["detail"]
    after = neha.get("/api/state")
    assert after.status_code == 200 and after.json()["version"] == before["version"]


def test_the_message_says_what_to_change(neha):
    r = neha.post("/api/clock", content='{"to": NaN}', headers=JSON)
    assert r.json()["detail"] == "Give a time of day between 0:00 and 24:00."
    r = neha.post("/api/clock", json={})
    assert r.json()["detail"] == "To: field required"
    r = neha.patch("/api/technicians/ravi", json={"shift_end": 7})
    assert r.status_code == 400 and "must end after it starts" in r.json()["detail"]


def test_unusable_characters_are_refused(neha):
    nobody = TestClient(app, raise_server_exceptions=False)
    tries = [
        (neha, "/api/events", r'{"kind": "message", "tech_id": "meena", "note": "a\u0000b"}'),
        (neha, "/api/events", r'{"kind": "message", "tech_id": "meena", "note": "\ud800"}'),
        (neha, "/api/bookings", r'{"car": "a\u0000b", "customer": "x", "type": "oil", "appointment": 12, "promised": 15}'),
        (neha, "/api/chat", r'{"message": "hi", "conversation_id": "x\u0000"}'),
        (nobody, "/api/auth/login", r'{"email": "a\u0000@x.in", "password": "secret"}'),
        (nobody, "/api/auth/signup", r'{"workshop": "a\u0000b", "name": "x", "email": "q@q.in", "password": "longpassword1"}'),
    ]
    for c, path, body in tries:
        assert c.post(path, content=body, headers=JSON).status_code == 422, (path, body)
    assert nobody.get("/api/auth/link/a%00b").status_code == 400
    ok = neha.post("/api/events", json={"kind": "message", "tech_id": "meena", "note": "लिफ्ट 2 खाली है 🚗\nThanks"})
    assert ok.status_code == 200


@pytest.mark.parametrize("row, says", [
    ("RO-1,Kwid,Mr. A,oil,nan,12:00,,,,,", "could not read a time"),
    ("RO-1,Kwid,Mr. A,oil,09:00,inf,,,,,", "could not read a time"),
    ("RO-1,Kwid,Mr. A,oil,09:00,12:00,,filter,Bosch,nan,", "part_eta"),
    ("RO-1,Kwid,Mr. A,oil,09:00,12:00,,filter,Bosch,soon,", "part_eta"),
    ("RO-1,,Mr. A,oil,09:00,12:00,,,,,", "the car is missing"),
    ("RO-1,Kw\x00id,Mr. A,oil,09:00,12:00,,,,,", "CSV UTF-8"),
])
def test_a_bad_bookings_file_is_refused(neha, row, says):
    with pytest.raises(CsvError, match=says):
        read_bookings(HEADER + row, set())
    r = neha.post("/api/day/upload", files={"bookings": ("day.csv", HEADER + row, "text/csv")})
    assert r.status_code == 400 and says in r.json()["detail"]
    assert len(neha.get("/api/state").json()["jobs"]) == 14


def test_a_bad_technicians_file_is_refused():
    for shift in ("nan,18:00", "18:00,08:00"):
        with pytest.raises(CsvError):
            read_technicians("name,bay,shift_start,shift_end\nRavi,Bay 1," + shift)


def test_a_day_that_could_not_be_opened_again_is_never_saved(db):
    """The last line of defence: whatever the way in, an unusable number is not saved and the day is kept."""
    from app.stores import Stores
    stores = Stores(db)
    lane: Lane = stores.lane("s01")
    rev, clock = lane.rev, lane.world.clock
    with pytest.raises(LaneError, match="nothing was changed"):
        with lane.acting("Neha"):
            lane.world.clock = float("nan")
    assert lane.rev == rev and lane.world.clock == clock
    assert Stores(db).lane("s01").world.clock == clock
