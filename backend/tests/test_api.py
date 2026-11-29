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


def test_day_survives_a_restart(client, tmp_path):
    from app.lane import Lane
    client.post("/api/clock", json={"to": 9.0})
    client.post("/api/events", json={"kind": "cancellation", "job_id": "ro-51013"})
    path = tmp_path / "state.json"
    lane.state_path, old = path, lane.state_path
    try:
        lane.save()
        again = Lane(state_path=path)
    finally:
        lane.state_path = old
    assert again.world.clock == 9.0
    assert again.state()["plan"] == lane.state()["plan"]
    assert again.state()["kpis"] == lane.state()["kpis"]
    assert len(again.log) == len(lane.log)
