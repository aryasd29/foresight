"""A technician sees their own bay and nothing about anyone else's: not on the screens, not through the assistant."""
import json

import pytest
from fastapi.testclient import TestClient

from app import assistant as ai
from app.assistant.config import AISettings
from app.assistant.agent import system_prompt
from app.auth import User
from app.main import app, auth, stores
from test_assistant import FakeModel, call, say, tool_result


def signed_in(user_id):
    c = TestClient(app)
    assert c.post(f"/api/auth/demo/{user_id}").status_code == 200
    return c


@pytest.fixture()
def neha():
    c = signed_in("neha")
    c.post("/api/day/sample")
    return c


@pytest.fixture()
def meena(neha):
    return signed_in("meena")


def secrets(whole: dict, tech_id: str = "meena") -> set[str]:
    """Everything about the other bays that must not reach this technician."""
    mine = set(whole["plan"][tech_id])
    jobs = whole["jobs"]
    words = {jobs[j][k] for j in jobs if j not in mine for k in ("id", "ro_number", "car", "customer")}
    words |= {v for t in whole["technicians"] if t["id"] != tech_id for v in (t["name"], t["bay"])}
    return words - {jobs[j][k] for j in mine for k in ("id", "ro_number", "car", "customer")}


def leaks(payload, words: set[str]) -> list[str]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return sorted(w for w in words if w in text)


def test_everything_a_technician_receives_is_about_their_own_bay(neha, meena):
    whole = neha.get("/api/state").json()
    words = secrets(whole)
    assert len(words) > 30 and leaks(whole, words), "the check itself works: a manager's day is full of them"
    s = meena.get("/api/state").json()
    assert list(s["jobs"]) == s["plan"]["meena"] == whole["plan"]["meena"] and [t["id"] for t in s["technicians"]] == ["meena"]
    assert set(s["forecast"]["jobs"]) == set(s["jobs"]) and set(s["forecast"]["idle"]) == {"meena"}
    assert s["forecast"]["jobs"] == {j: whole["forecast"]["jobs"][j] for j in s["jobs"]}, "the same forecast the manager sees"
    assert s["kpis"]["scheduled"] == len(s["forecast"]["jobs"]) < whole["kpis"]["scheduled"]
    assert leaks(s, words) == []
    job = s["plan"]["meena"][0]
    for answer in (meena.get(f"/api/jobs/{job}/explain"), meena.get("/api/notifications"), meena.get("/api/pulse"),
                   meena.post("/api/events", json={"kind": "message", "note": "hello"})):
        assert answer.status_code == 200 and leaks(answer.json(), words) == [], answer.url


def test_the_whole_workshop_pages_are_closed_to_technicians(neha, meena):
    other = neha.get("/api/state").json()["plan"]["arjun"][0]
    for path in ("/api/learned", "/api/compare"):
        assert meena.get(path).status_code == 403, path
        for who in ("neha", "vikram", "sana"):
            assert signed_in(who).get(path).status_code == 200, (who, path)
    r = meena.get(f"/api/jobs/{other}/explain")
    assert r.status_code == 404 and r.json()["detail"] == "That car isn't in your bay."
    assert meena.get("/api/jobs/no-such-car/explain").json() == r.json(), "a car elsewhere looks the same as no car at all"


def test_managers_admins_and_view_only_still_see_the_whole_day(neha):
    whole = neha.get("/api/state").json()
    assert len(whole["technicians"]) == 5 and len(whole["jobs"]) == 14
    for who in ("vikram", "sana"):
        assert signed_in(who).get("/api/state").json() == whole, who


def test_a_bay_is_sent_in_the_same_shape_as_the_whole_day(neha):
    """The screens read either. If this fails after adding something to Lane.state(), decide whether a technician may
    see it and add it to Lane.bay_state() too."""
    lane = stores.lane("s01")
    whole, bay = lane.state(), lane.bay_state("meena")
    assert set(bay) == set(whole)
    assert set(bay["kpis"]) == set(whole["kpis"]) and set(bay["forecast"]) == set(whole["forecast"])


@pytest.mark.parametrize("tech_id", [None, "", "ghost"])
def test_a_technician_without_a_bay_sees_nothing(neha, tech_id):
    s = stores.lane("s01").bay_state(tech_id)
    assert s["jobs"] == s["plan"] == s["forecast"]["jobs"] == {} and s["technicians"] == [] and s["kpis"]["scheduled"] == 0
    before = auth.users.get("meena").tech_id
    try:
        auth.users.update("meena", tech_id=tech_id)
        c = signed_in("meena")
        assert c.get("/api/state").json()["jobs"] == {}
        job = neha.get("/api/state").json()["plan"]["meena"][0]
        assert c.get(f"/api/jobs/{job}/explain").status_code == 404
        assert "isn't linked to a bay" in c.post("/api/chat", json={"message": "what is next?"}).json()["reply"]
    finally:
        auth.users.update("meena", tech_id=before)


def test_a_car_appears_and_disappears_as_it_changes_bays(neha, meena):
    whole = neha.get("/api/state").json()
    job = next(j for j in whole["plan"]["arjun"] if whole["jobs"][j]["status"] == "scheduled")
    assert job not in meena.get("/api/state").json()["jobs"]
    neha.post("/api/moves", json={"job_id": job, "tech_id": "meena"})
    assert job in meena.get("/api/state").json()["jobs"] and meena.get(f"/api/jobs/{job}/explain").status_code == 200
    neha.post("/api/moves", json={"job_id": job, "tech_id": "arjun"})
    assert job not in meena.get("/api/state").json()["jobs"] and meena.get(f"/api/jobs/{job}/explain").status_code == 404


def test_colleagues_speeds_stay_out_of_a_cars_history(neha):
    """Why Foresight moved a car often says how fast each of two technicians is."""
    lane = stores.lane("s01")
    lane.replan()
    names = {t.id: t.name for t in lane.world.techs.values()}
    compared = 0
    for tech_id, queue in lane.world.plan.items():
        for job in queue:
            compared += sum("book time" in d for d in lane.explain(job)["decisions"])
            mine = lane.bay_explain(job, tech_id)
            assert leaks(mine["decisions"], {n for t, n in names.items() if t != tech_id}) == []
            assert not any("book time" in d for d in mine["decisions"])
    assert compared, "the manager's version does compare technicians, so there was something to leave out"


# ---------------------------------------------------------------- the assistant
MEENA = User(id="meena", name="Meena", email="m@x", role="technician", store_id="s01", tech_id="meena")
NEHA = User(id="neha", name="Neha Rao", email="n@x", role="manager", store_id="s01")


def test_the_assistants_tools_read_only_the_technicians_bay(neha):
    lane = stores.lane("s01")
    words = secrets(lane.state())
    other = next(j for t, q in lane.world.plan.items() if t != "meena" for j in q)
    car = lane.world.jobs[other]
    seen = []

    def keep(messages, tools):
        seen.append(tool_result(messages))
        return say("ok")
    m = FakeModel(call("get_lane_overview"), keep, call("get_bay_status"), keep, call("explain_car", car=car.car), keep,
                  call("find_car", car=car.customer), keep, call("get_learned_patterns"), keep, call("get_activity_log"), keep,
                  call("get_recommendations"), keep, call("what_if_technician_leaves", technician="Arjun", leave_at="2 PM"), keep)
    a = ai.create(AISettings(api_key="x"), m)
    for _ in range(8):
        a.chat(MEENA, lane, "BN", "tell me", None)
    overview, bays, *refused = seen
    assert len(overview["cars"]) == len(lane.world.plan["meena"]) and [b["technician"] for b in bays["bays"]] == ["Meena"]
    assert leaks([overview, bays], words) == []
    assert all("error" in r for r in refused), refused
    # the refusals repeat the question back, so leave what was asked out of the search
    assert leaks(refused, words - {car.car, car.customer}) == []
    offered = {t["function"]["name"] for t in m.calls[0][1]}
    assert offered == {"get_lane_overview", "find_car", "explain_car", "get_bay_status"}


def test_the_assistant_is_told_what_a_technician_may_see(neha):
    lane = stores.lane("s01")
    prompt = system_prompt(MEENA, "BN", lane, {})
    assert "only their own bay" in prompt and "My day" in prompt
    # never name a tool or page they don't have: asking for a missing tool fails the whole answer
    for word in ("get_recommendations", "propose_", "Insights", "Optimise"):
        assert word not in prompt and word in system_prompt(NEHA, "BN", lane, {}), word


@pytest.mark.parametrize("question", ["Which cars are at risk?", "What should I do next?", "What is next in my bay?",
                                      "What if Ravi leaves at 3 PM?", "What is Arjun working on?", "Why is the {car} at risk?",
                                      "What is {customer} waiting for?", "Which bays are blocked?", "Who is the slowest technician?",
                                      "how does this work?"])
def test_built_in_answers_keep_to_the_technicians_bay(neha, meena, question):
    whole = neha.get("/api/state").json()
    other = whole["jobs"][whole["plan"]["arjun"][0]]
    r = meena.post("/api/chat", json={"message": question.format(**other)}).json()
    assert r["source"] == "rules" and r["reply"] and leaks(r["reply"], secrets(whole)) == []
    if "leaves" in question:
        assert "Only a service manager" in r["reply"]


def test_built_in_answers_still_help_with_their_own_cars(neha, meena):
    mine = meena.get("/api/state").json()
    first = mine["jobs"][mine["plan"]["meena"][0]]
    assert first["car"] in meena.post("/api/chat", json={"message": "what's next?"}).json()["reply"]
    assert first["customer"] in meena.post("/api/chat", json={"message": f"why is the {first['car']} at risk?"}).json()["reply"]
