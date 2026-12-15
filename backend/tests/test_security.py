"""Sign-in, roles, store isolation and the audit trail."""
import pytest
from fastapi.testclient import TestClient

from app.auth import Sessions, User, hash_password, verify_password
from app.main import DATA, app, auth, db


def signed_in(who: str) -> TestClient:
    c = TestClient(app)
    assert c.post(f"/api/auth/demo/{who}").status_code == 200
    return c


@pytest.fixture()
def manager():
    c = signed_in("neha")
    c.post("/api/day/sample")
    return c


def test_everything_needs_sign_in():
    c = TestClient(app)
    assert c.get("/api/health").status_code == 200  # health stays public for Docker
    for method, path in [("get", "/api/state"), ("post", "/api/replan"), ("post", "/api/chat"), ("get", "/api/users")]:
        r = c.get(path) if method == "get" else c.post(path, json={})
        assert r.status_code == 401, path


def test_password_sign_in_and_sign_out():
    c = TestClient(app)
    bad = c.post("/api/auth/login", json={"email": "neha@bnmotors.in", "password": "wrong"})
    assert bad.status_code == 401 and "don't match" in bad.json()["detail"]
    ok = c.post("/api/auth/login", json={"email": "NEHA@bnmotors.in", "password": "test-password-123"})
    assert ok.status_code == 200 and ok.json()["user"]["role"] == "manager"
    assert c.get("/api/auth/me").json()["store"]["name"] == "Bengaluru North"
    token = c.cookies.get("fs_session")
    c.post("/api/auth/logout")
    c.cookies.set("fs_session", token)  # a stolen copy of the old cookie must not work either
    assert c.get("/api/state").status_code == 401


def test_password_hashing():
    h = hash_password("s3cret-pass")
    assert h.startswith("pbkdf2_sha256$") and "s3cret" not in h
    assert verify_password("s3cret-pass", h) and not verify_password("s3cret-pasS", h)
    assert hash_password("same") != hash_password("same")  # salted


def test_tampered_or_foreign_tokens_are_rejected():
    s = Sessions("key-a")
    u = User(id="neha", name="N", email="n@x", role="manager", store_id="s01")
    t = s.issue(u)
    assert s.read(t)["uid"] == "neha"
    body, sig = t.rsplit(".", 1)
    assert s.read(body + "." + sig[:-2] + "xx") is None
    assert Sessions("key-b").read(t) is None


def test_viewer_can_look_and_simulate_but_not_change(manager):
    v = signed_in("sana")
    assert v.get("/api/state").status_code == 200
    assert v.post("/api/whatif", json={"tech_id": "arjun", "leave_at": 14}).status_code == 200
    for path, body in [("/api/replan", None), ("/api/recommendations/0/apply", None), ("/api/clock", {"to": 9}),
                       ("/api/bookings", {"car": "Kwid", "customer": "A", "type": "oil", "appointment": 12, "promised": 15}),
                       ("/api/settings", {"autopilot": False}), ("/api/plan/undo-moves", None)]:
        r = v.post(path, json=body)
        assert r.status_code == 403 and "View only" in r.json()["detail"], path


def test_technician_reports_only_on_own_bay(manager):
    t = signed_in("meena")  # Meena, Bay 2
    s = manager.get("/api/state").json()
    mine = s["plan"]["meena"][0]
    other = s["plan"]["arjun"][0]
    r = t.post("/api/events", json={"kind": "job_overrun", "job_id": mine, "extra_hours": 0.5})
    assert r.status_code == 200
    entry = next(e for e in manager.get("/api/state").json()["log"] if e["agent"] == "Event")
    assert entry["by"] == "Meena"
    assert t.post("/api/events", json={"kind": "job_overrun", "job_id": other, "extra_hours": 0.5}).status_code == 403
    assert t.post("/api/events", json={"kind": "walk_in", "walk_in": {"car": "X", "customer": "Y", "type": "oil", "appointment": 0, "promised": 15}}).status_code == 403
    assert t.post("/api/replan").status_code == 403
    assert t.post("/api/whatif", json={"tech_id": "arjun", "leave_at": 14}).status_code == 403


def test_stores_are_isolated(manager):
    other = signed_in("joel")  # manager at Whitefield
    s1, s2 = manager.get("/api/state").json(), other.get("/api/state").json()
    assert s1["jobs"] and not s2["jobs"]  # Whitefield starts with an empty day
    some_job = next(iter(s1["jobs"]))
    assert other.get(f"/api/jobs/{some_job}/explain").status_code == 404
    other.post("/api/bookings", json={"car": "Polo", "customer": "Mr. D", "type": "oil", "appointment": 10, "promised": 12})
    assert not any(j["car"] == "Polo" for j in manager.get("/api/state").json()["jobs"].values())
    assert all(u["store_id"] == "s01" for u in signed_in("vikram").get("/api/users").json())


def test_admin_manages_accounts_in_own_store(manager):
    a = signed_in("vikram")
    assert manager.get("/api/users").status_code == 403
    r = a.post("/api/users", json={"name": "Farah", "email": "farah@bnmotors.in", "role": "viewer", "password": "long-enough-pw"})
    assert r.status_code == 200 and r.json()["role"] == "viewer"
    uid = r.json()["id"]
    assert a.post("/api/users", json={"name": "F2", "email": "farah@bnmotors.in", "role": "viewer", "password": "long-enough-pw"}).status_code == 400
    assert a.post("/api/users", json={"name": "T", "email": "t@bnmotors.in", "role": "technician", "password": "long-enough-pw"}).status_code == 400
    assert a.patch(f"/api/users/{uid}", json={"role": "manager"}).json()["role"] == "manager"
    assert a.patch("/api/users/vikram", json={"role": "viewer"}).status_code == 400
    assert a.patch("/api/users/joel", json={"role": "viewer"}).status_code == 404  # other store
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": "farah@bnmotors.in", "password": "long-enough-pw"}).status_code == 200
    assert a.delete(f"/api/users/{uid}").status_code == 200
    assert auth.users.get(uid) is None


def test_audit_trail_records_access(manager):
    signed_in("sana").post("/api/replan")
    rows = signed_in("vikram").get("/api/audit").json()
    assert any(r["action"] == "refused" and r["user"] == "Sana M" for r in rows)
    assert any(r["action"] == "signed in" for r in rows)
    assert db.kind == "postgres" or (DATA / "foresight.db").exists(), "kept in the database file"


def test_changes_record_who_made_them(manager):
    s = manager.post("/api/replan").json()
    assert s["log"][0]["by"] == "Neha Rao"



def test_plan_preview_changes_nothing(manager):
    before = manager.get("/api/state").json()["plan"]
    r = manager.get("/api/replan/preview")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"changes", "before", "after"}
    assert manager.get("/api/state").json()["plan"] == before
    assert signed_in("meena").get("/api/replan/preview").status_code == 403
