"""Signing up a workshop, invites, resets, password changes and sign-in limits."""
import itertools

from fastapi.testclient import TestClient

from app.main import app

_n = itertools.count()


def fresh_email() -> str:
    return f"person{next(_n)}@example.com"


def signed_in(who: str) -> TestClient:
    c = TestClient(app)
    assert c.post(f"/api/auth/demo/{who}").status_code == 200
    return c


def test_sign_up_creates_a_separate_workshop():
    c = TestClient(app)
    email = fresh_email()
    r = c.post("/api/auth/signup", json={"name": "Asha K", "email": email, "password": "garage-2026",
                                         "workshop": "Indiranagar Motors"})
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["user"]["role"] == "admin" and me["store"]["name"] == "Indiranagar Motors"
    assert c.get("/api/state").json()["jobs"]  # starts with a sample day to try things on
    neha_ids = {u["id"] for u in signed_in("vikram").get("/api/users").json()}
    assert me["user"]["id"] not in neha_ids  # Bengaluru North can't see the new workshop's people
    again = TestClient(app).post("/api/auth/signup", json={"name": "B", "email": email, "password": "garage-2026",
                                                            "workshop": "Other"})
    assert again.status_code == 400 and "already has an account" in again.json()["detail"]
    same = TestClient(app).post("/api/auth/signup", json={"name": "B", "email": fresh_email(), "password": "garage-2026",
                                                           "workshop": "indiranagar motors"})
    assert same.status_code == 400 and "already exists" in same.json()["detail"]
    weak = TestClient(app).post("/api/auth/signup", json={"name": "B", "email": fresh_email(), "password": "aaaaaaaa",
                                                           "workshop": "Weak Pw"})
    assert weak.status_code == 400 and "too easy" in weak.json()["detail"]
    bad = TestClient(app).post("/api/auth/signup", json={"name": "B", "email": "not-an-email", "password": "garage-2026",
                                                          "workshop": "Bad Email"})
    assert bad.status_code == 400 and "valid email" in bad.json()["detail"]


def test_invite_link_adds_a_technician_once():
    admin = signed_in("vikram")
    inv = admin.post("/api/invites", json={"role": "technician", "tech_id": "kiran"}).json()
    code = inv["path"].split("/")[-1]
    assert any(x["id"] == inv["id"] for x in admin.get("/api/invites").json())
    info = TestClient(app).get(f"/api/auth/link/{code}").json()
    assert info["kind"] == "invite" and info["store"] == "Bengaluru North" and info["bay"] == "Kiran, Bay 5"
    c = TestClient(app)
    email = fresh_email()
    r = c.post("/api/auth/join", json={"code": code, "name": "Kiran R", "email": email, "password": "bay-five-55"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["tech_id"] == "kiran" and r.json()["user"]["role"] == "technician"
    reuse = TestClient(app).post("/api/auth/join", json={"code": code, "name": "X", "email": fresh_email(), "password": "bay-five-55"})
    assert reuse.status_code == 404 and "already been used" in reuse.json()["detail"]
    assert signed_in("neha").post("/api/invites", json={"role": "viewer"}).status_code == 403  # admins only


def test_invite_for_one_email_and_cancelling():
    admin = signed_in("vikram")
    email = fresh_email()
    inv = admin.post("/api/invites", json={"role": "viewer", "email": email}).json()
    code = inv["path"].split("/")[-1]
    wrong = TestClient(app).post("/api/auth/join", json={"code": code, "name": "X", "email": fresh_email(), "password": "pass-word-1"})
    assert wrong.status_code == 400 and email in wrong.json()["detail"]
    assert admin.delete(f"/api/invites/{inv['id']}").status_code == 200
    gone = TestClient(app).post("/api/auth/join", json={"code": code, "name": "X", "email": email, "password": "pass-word-1"})
    assert gone.status_code == 404


def _new_viewer() -> tuple[str, str]:
    admin = signed_in("vikram")
    code = admin.post("/api/invites", json={"role": "viewer"}).json()["path"].split("/")[-1]
    email = fresh_email()
    r = TestClient(app).post("/api/auth/join", json={"code": code, "name": "Ravi P", "email": email, "password": "first-pass-1"})
    return r.json()["user"]["id"], email


def test_reset_link_sets_a_new_password_and_ends_old_sessions():
    uid, email = _new_viewer()
    old = TestClient(app)
    assert old.post("/api/auth/login", json={"email": email, "password": "first-pass-1"}).status_code == 200
    link = signed_in("vikram").post(f"/api/users/{uid}/reset-link").json()
    code = link["path"].split("/")[-1]
    assert TestClient(app).get(f"/api/auth/link/{code}").json()["email"] == email
    c = TestClient(app)
    assert c.post("/api/auth/reset", json={"code": code, "password": "second-pass-2"}).status_code == 200
    assert c.get("/api/state").status_code == 200
    assert old.get("/api/state").status_code == 401  # signed out everywhere else
    assert TestClient(app).post("/api/auth/login", json={"email": email, "password": "second-pass-2"}).status_code == 200
    assert TestClient(app).post("/api/auth/reset", json={"code": code, "password": "third-pass-3"}).status_code == 404


def test_change_password():
    uid, email = _new_viewer()
    c = TestClient(app)
    c.post("/api/auth/login", json={"email": email, "password": "first-pass-1"})
    other = TestClient(app)
    other.post("/api/auth/login", json={"email": email, "password": "first-pass-1"})
    bad = c.post("/api/auth/password", json={"current": "nope-nope-1", "new": "brand-new-9"})
    assert bad.status_code == 400 and "current password" in bad.json()["detail"]
    assert c.post("/api/auth/password", json={"current": "first-pass-1", "new": "brand-new-9"}).status_code == 200
    assert c.get("/api/state").status_code == 200       # this device carries on
    assert other.get("/api/state").status_code == 401   # the other one has to sign in again


def test_too_many_wrong_passwords_pause_sign_in():
    uid, email = _new_viewer()
    c = TestClient(app)
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": email, "password": "wrong-wrong"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": email, "password": "first-pass-1"})
    assert r.status_code == 429 and "Try again in" in r.json()["detail"]


def test_removing_a_technician_unlinks_their_account():
    admin = signed_in("vikram")
    admin.post("/api/day/sample")
    admin.post("/api/technicians", json={"name": "Farah", "bay": "Bay 6"})
    code = admin.post("/api/invites", json={"role": "technician", "tech_id": "farah"}).json()["path"].split("/")[-1]
    email = fresh_email()
    uid = TestClient(app).post("/api/auth/join", json={"code": code, "name": "Farah", "email": email,
                                                       "password": "bay-six-66"}).json()["user"]["id"]
    admin.delete("/api/technicians/farah")
    assert next(u for u in admin.get("/api/users").json() if u["id"] == uid)["tech_id"] is None


def test_one_browser_is_one_person_and_signing_in_again_ends_the_old_session():
    c = signed_in("neha")
    neha_token = c.cookies.get("fs_session")
    assert c.post("/api/auth/demo/meena").status_code == 200  # someone else signs in on the same browser
    assert c.get("/api/auth/me").json()["user"]["id"] == "meena"
    # Neha's session ended with that sign-in: a copy of her old cookie no longer works anywhere
    old = TestClient(app)
    old.cookies.set("fs_session", neha_token)
    assert old.get("/api/auth/me").status_code == 401
    # a different browser keeps its own sign-in
    assert signed_in("vikram").get("/api/auth/me").json()["user"]["id"] == "vikram"


def test_signing_out_stays_signed_out_after_a_restart():
    from app.auth import Sessions
    from app.main import auth, db
    c = signed_in("sana")
    token = c.cookies.get("fs_session")
    assert c.post("/api/auth/logout").status_code == 200
    restarted = Sessions("test-secret", db)  # what the server builds when it starts again
    assert restarted.read(token) is None
    assert auth.sessions.read(token) is None


def test_the_demo_admin_can_need_a_password(db, monkeypatch):
    from app import main
    from app.auth import from_env, verify_password
    locked = from_env(db)
    assert locked.needs_password("vikram") is False  # no password set: one click, as on your own computer
    before = locked.users.get("vikram").password_hash
    monkeypatch.setenv("FORESIGHT_ADMIN_PASSWORD", "blue-garage-door")
    locked = from_env(db)  # what the server does when it starts with the setting
    after = locked.users.get("vikram").password_hash
    assert locked.needs_password("vikram") and not locked.needs_password("neha")
    assert after != before and verify_password("blue-garage-door", after)  # so anyone signed in as the admin is signed out
    assert from_env(db).users.get("vikram").password_hash == after  # starting again changes nothing

    monkeypatch.setattr(main, "auth", locked)
    c = TestClient(app)
    r = c.post("/api/auth/demo/vikram")
    assert r.status_code == 403 and "password" in r.json()["detail"] and c.get("/api/auth/me").status_code == 401
    assert {a["id"] for a in c.get("/api/auth/demo-accounts").json() if a["needs_password"]} == {"vikram"}
    assert c.post("/api/auth/login", json={"email": "vikram@bnmotors.in", "password": "a-wrong-guess"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "vikram@bnmotors.in", "password": "blue-garage-door"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
    assert TestClient(app).post("/api/auth/demo/neha").status_code == 200  # the others keep their buttons


def test_demo_sign_in_only_opens_the_demo_accounts():
    c = TestClient(app)
    email = fresh_email()
    me = c.post("/api/auth/signup", json={"name": "Priya S", "email": email, "password": "garage-2026",
                                          "workshop": "Koramangala Motors"}).json()
    listed = {a["id"] for a in TestClient(app).get("/api/auth/demo-accounts").json()}
    assert me["user"]["id"] not in listed and {"neha", "meena", "vikram"} <= listed
    r = TestClient(app).post(f"/api/auth/demo/{me['user']['id']}")
    assert r.status_code == 404  # a real account can't be opened with one click


def _new_workshop(name: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/signup", json={"name": "Asha K", "email": fresh_email(), "password": "garage-2026", "workshop": name})
    assert r.status_code == 200, r.text
    return c


def test_screens_can_tell_a_sample_day_and_a_demo_workshop():
    c = _new_workshop(f"Sample Check {next(_n)}")
    assert c.get("/api/auth/me").json()["store"]["demo"] is False
    assert c.get("/api/state").json()["day_kind"] == "sample"
    assert c.post("/api/day/empty").json()["day_kind"] == "empty"
    csv = "ro_number,car,customer,job_type,appointment,promised\nRO-1,Swift,Ravi,oil,09:00,11:00\n"
    r = c.post("/api/day/upload", files={"bookings": ("day.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["day_kind"] == "upload"
    assert signed_in("vikram").get("/api/auth/me").json()["store"]["demo"] is True


def test_a_day_saved_before_day_kind_existed_is_still_known_as_sample():
    from app.lane import Lane
    from app.main import stores
    old = Lane(learned=stores._learned).snapshot()
    del old["day_kind"]
    lane = Lane(learned=stores._learned)
    lane.load_empty()
    lane.restore(old)
    assert lane.day_kind == "sample"


def test_an_admin_renames_their_own_workshop():
    first = f"Bannerghatta Sevice {next(_n)}"
    c = _new_workshop(first)
    fixed = first.replace("Sevice", "Service")
    r = c.patch("/api/store", json={"name": f"  {fixed} "})
    assert r.status_code == 200, r.text
    assert r.json()["store"]["name"] == fixed and c.get("/api/auth/me").json()["store"]["name"] == fixed
    assert any(a["action"] == "renamed workshop" for a in c.get("/api/audit").json())
    # another workshop's name, in any case, is refused
    taken = c.patch("/api/store", json={"name": "bengaluru north"})
    assert taken.status_code == 400 and "already has that name" in taken.json()["detail"]
    # the demo workshops keep their names, and only admins may rename
    assert signed_in("vikram").patch("/api/store", json={"name": "Elsewhere"}).status_code == 403
    assert signed_in("neha").patch("/api/store", json={"name": "Elsewhere"}).status_code == 403
    assert signed_in("vikram").get("/api/auth/me").json()["store"]["name"] == "Bengaluru North"
