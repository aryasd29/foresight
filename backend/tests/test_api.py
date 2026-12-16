import pytest
from fastapi.testclient import TestClient

from app.main import app, stores

lane = stores.lane("s01")


@pytest.fixture()
def client():
    c = TestClient(app)
    assert c.post("/api/auth/demo/neha").status_code == 200  # service manager, Bengaluru North
    c.post("/api/day/sample")
    return c


def test_state_has_forecast_for_every_booking(client):
    s = client.get("/api/state").json()
    assert s["clock"] == 8.0
    scheduled = {j for q in s["plan"].values() for j in q}
    assert scheduled == set(s["forecast"]["jobs"])
    assert s["kpis"]["at_risk"] >= 1


def test_full_day_with_disruptions(client):
    s = client.post("/api/replan").json()
    assert any(e["agent"] in ("Dispatch", "Parts") for e in s["log"])

    s = client.post("/api/clock", json={"to": 9.25}).json()
    assert s["clock"] == 9.25
    assert any(j["status"] in ("in_progress", "done") for j in s["jobs"].values())

    s = client.post("/api/events", json={"kind": "part_delay", "job_id": "ro-51004", "new_eta": 12.5}).json()
    assert s["log"][0]["agent"] in ("Dispatch", "Parts", "Customer", "Event")

    s = client.post("/api/events", json={"kind": "cancellation", "job_id": "ro-51013"}).json()
    assert "ro-51013" not in {j for q in s["plan"].values() for j in q}

    walk = {"car": "Ioniq 5", "customer": "Mr. Shah", "type": "ev", "appointment": 0, "promised": 12.75, "urgent": True}
    s = client.post("/api/events", json={"kind": "walk_in", "walk_in": walk}).json()
    ioniq = next(j for j in s["jobs"].values() if j["car"] == "Ioniq 5")
    tech = next(t for t, q in s["plan"].items() if ioniq["id"] in q)
    assert next(t for t in s["technicians"] if t["id"] == tech)["ev_certified"]

    c = client.get("/api/compare").json()
    rows = {r["label"]: r for r in c["rows"]}
    assert rows["Expected late pickups"]["with"] <= rows["Expected late pickups"]["without"]


def test_validation_errors_are_readable(client):
    r = client.post("/api/clock", json={"to": 7})
    assert r.status_code == 400 and "forward" in r.json()["detail"]
    r = client.post("/api/events", json={"kind": "part_delay", "job_id": "ro-51001", "new_eta": 12})
    assert r.status_code == 400 and "not waiting on a part" in r.json()["detail"]
    r = client.post("/api/bookings", json={"car": "Kwid", "customer": "A", "type": "oil", "appointment": 12, "promised": 11})
    assert r.status_code == 400


def test_add_and_remove_booking(client):
    s = client.post("/api/bookings", json={"car": "Kwid", "customer": "Ms. Rai", "type": "oil", "appointment": 12, "promised": 15}).json()
    jid = next(j for j, v in s["jobs"].items() if v["car"] == "Kwid")
    assert jid in s["forecast"]["jobs"]
    s = client.delete(f"/api/bookings/{jid}").json()
    assert jid not in s["jobs"]


def test_upload_bookings_csv(client):
    csv_text = ("ro_number,car,customer,job_type,appointment,promised,technician_id,part_name,part_supplier,part_eta,sister_store_has_part\n"
                "RO-1,Polo,Mr. A,oil,08:00,10:00,,,,,\n"
                "RO-2,Kona EV,Ms. B,ev,09:00,12:00,,,,,\n")
    r = client.post("/api/day/upload", files={"bookings": ("day.csv", csv_text, "text/csv")})
    assert r.status_code == 200
    s = r.json()
    assert len(s["jobs"]) == 2
    bad = client.post("/api/day/upload", files={"bookings": ("bad.csv", "car,customer\nx,y\n", "text/csv")})
    assert bad.status_code == 400 and "missing columns" in bad.json()["detail"]


def test_chat_without_a_model_is_labelled(client):
    r = client.post("/api/chat", json={"message": "Why is the Creta at risk?"}).json()
    assert r["source"] == "rules" and r["status"] == "model_unavailable" and "Creta" in r["reply"]
    assert "not the language model" in r["note"]
    r = client.post("/api/chat", json={"message": "What if Arjun leaves at 2 PM?"}).json()
    assert "Arjun" in r["reply"] and "what-if" in r["reply"]


def test_technicians_can_be_added_and_removed(client):
    s = client.post("/api/technicians", json={"name": "Farah", "bay": "Bay 6", "ev_certified": True}).json()
    assert any(t["id"] == "farah" and t["ev_certified"] for t in s["technicians"])
    assert client.delete("/api/technicians/ravi").status_code == 400  # still has cars
    s = client.delete("/api/technicians/farah").json()
    assert all(t["id"] != "farah" for t in s["technicians"])


def test_day_survives_a_restart(client):
    from app.lane import Lane
    client.post("/api/clock", json={"to": 9.0})
    client.post("/api/events", json={"kind": "cancellation", "job_id": "ro-51013"})
    again = Lane(db=lane.db, store_id=lane.store_id, learned=lane.learned)
    assert again.world.clock == 9.0
    assert again.state()["plan"] == lane.state()["plan"]
    assert again.state()["kpis"] == lane.state()["kpis"]
    assert len(again.log) == len(lane.log)


def _move_one_car(client, plan):
    """Move the first car that some other technician can take; returns its id and the new state."""
    for tech, queue in plan.items():
        for job in queue:
            for other in plan:
                if other != tech:
                    r = client.post("/api/moves", json={"job_id": job, "tech_id": other})
                    if r.status_code == 200:
                        return job, r.json()
    raise AssertionError("no car could be moved")


def test_moves_by_hand_can_be_undone(client):
    planned = client.post("/api/replan").json()["plan"]
    r = client.post("/api/plan/undo-moves")
    assert r.status_code == 400 and "no moves" in r.json()["detail"].lower()

    moved, s = _move_one_car(client, planned)
    assert [m["job_id"] for m in s["hand_moves"]] == [moved] and s["plan"] != planned

    s = client.post("/api/plan/undo-moves").json()
    assert s["plan"] == planned and s["hand_moves"] == []
    assert s["log"][0]["agent"] == "Manager" and "where Foresight had planned" in s["log"][0]["text"]


def test_moving_a_car_back_by_hand_clears_the_undo(client):
    planned = client.post("/api/replan").json()["plan"]
    moved, s = _move_one_car(client, planned)
    home = next(t for t, q in planned.items() if moved in q)
    s = client.post("/api/moves", json={"job_id": moved, "tech_id": home, "position": planned[home].index(moved)}).json()
    assert s["plan"] == planned and s["hand_moves"] == []


def test_a_new_foresight_plan_is_the_one_to_go_back_to(client):
    from app.lane import Lane
    planned = client.post("/api/replan").json()["plan"]
    _move_one_car(client, planned)
    again = Lane(store_id="s01", learned=lane.learned)  # in memory only, so undoing here leaves the saved day alone
    again.restore(lane.snapshot())
    assert again.state()["hand_moves"] == lane.state()["hand_moves"] != [], "a restart keeps the moves and the plan to go back to"
    again.undo_hand_moves()
    assert again.state()["plan"] == planned

    s = client.post("/api/replan").json()
    assert s["hand_moves"] == [], "once Foresight re-plans, its new plan is the one to go back to"


def test_the_bookings_template_downloads_as_a_csv_file(client):
    r = client.get("/api/day/template.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    assert r.text.startswith("ro_number,car,customer")
