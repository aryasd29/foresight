"""The public site: one visitor can't use everything up, the demo resets in one click, and the daily call works."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import main
from app.auth import Throttle
from app.main import app


def demo(who: str) -> TestClient:
    c = TestClient(app)
    assert c.post(f"/api/auth/demo/{who}").status_code == 200
    return c


def test_the_sample_day_turns_automatic_fixes_back_on():
    neha = demo("neha")
    assert neha.post("/api/settings", json={"autopilot": False}).json()["autopilot"] is False
    s = neha.post("/api/day/sample").json()
    assert s["autopilot"] is True and s["clock"] == 8.0
    assert neha.get("/api/state").json()["autopilot"] is True


def test_one_visitor_cannot_create_workshop_after_workshop(monkeypatch):
    monkeypatch.setattr(main, "_visitor", lambda request: request.headers["x-who"])
    monkeypatch.setattr(main.signup_limit, "limit", 2)

    def create(who):
        tag = uuid.uuid4().hex[:8]
        return TestClient(app).post("/api/auth/signup", headers={"x-who": who}, json={
            "name": "Asha", "email": f"{tag}@x.in", "password": "a-long-password-9", "workshop": f"Shop {tag}"})
    assert [create("a").status_code for _ in range(3)] == [200, 200, 429]
    assert "Try again in" in create("a").json()["detail"]
    assert create("b").status_code == 200  # somebody else is not affected


def test_questions_are_limited_per_person(monkeypatch):
    monkeypatch.setattr(main.ask_limit, "limit", 2)
    sana, joel = demo("sana"), demo("joel")
    main.db.run("DELETE FROM sign_in_failures WHERE email LIKE 'ask:%'")
    ask = lambda c: c.post("/api/chat", json={"message": "Which car is most at risk?"}).status_code  # noqa: E731
    assert [ask(sana) for _ in range(3)] == [200, 200, 429]
    assert ask(joel) == 200


def test_a_faked_address_header_is_ignored_unless_on_vercel(monkeypatch):
    class Req:
        headers = {"x-real-ip": "1.2.3.4"}
        client = type("C", (), {"host": "9.9.9.9"})
    here = main._visitor(Req)
    monkeypatch.setenv("VERCEL", "1")
    there = main._visitor(Req)
    assert here != there and "1.2.3.4" not in there


def test_limits_share_a_table_without_forgetting_each_other(db):
    wrong, asks = Throttle(2, 600, db), Throttle(1, 1, db)
    wrong.fail("a@x.in")
    asks.take("ask:neha")
    wrong.fail("a@x.in")
    assert wrong.wait_s("a@x.in") > 0      # the short limit did not clear the long one's count
    assert wrong.wait_s("ask:neha") == 0


@pytest.mark.parametrize("who", [None, "meena"])
def test_the_daily_call_answers_and_gives_nothing_away(who):
    c = demo(who) if who else TestClient(app)
    r = c.get("/api/keep-awake")
    assert r.status_code == 200 and r.json() == {"ok": True}
