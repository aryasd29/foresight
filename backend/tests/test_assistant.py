"""Ask Foresight with a scripted fake model: no network and no API key needed."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import assistant as ai
from app.assistant.config import AISettings
from app.assistant import agent as agent_mod
from app.assistant.providers import ModelTurn, ModelUnavailable, OpenAICompatibleProvider, ToolCall
from app.auth import User
from app.lane import Lane
from app.main import stores

NEHA = User(id="neha", name="Neha Rao", email="n@x", role="manager", store_id="s01")
SANA = User(id="sana", name="Sana M", email="s@x", role="viewer", store_id="s01")
MEENA = User(id="meena", name="Meena", email="m@x", role="technician", store_id="s01", tech_id="meena")
JOEL = User(id="joel", name="Joel D", email="j@x", role="manager", store_id="s02")


class FakeModel:
    name, model = "fake", "fake-model"

    def __init__(self, *steps):
        self.steps, self.calls = list(steps), []

    def chat(self, messages, tools, deadline=None):
        self.calls.append((json.loads(json.dumps(messages)), tools))
        s = self.steps.pop(0)
        return s(messages, tools) if callable(s) else s


def call(name, **args):
    return ModelTurn(None, [ToolCall(f"c_{name}_{len(args)}", name, args)])


def say(text):
    return ModelTurn(text)


def tool_result(messages):
    return json.loads([m for m in messages if m["role"] == "tool"][-1]["content"])


@pytest.fixture()
def lane():
    return Lane(learned=stores._learned)


def bot(*steps):
    m = FakeModel(*steps)
    return ai.create(AISettings(api_key="x"), m), m


def test_greeting_needs_no_tools(lane):
    a, m = bot(say("Hi Neha! Want a quick look at today?"))
    r = a.chat(NEHA, lane, "Bengaluru North", "hi", None)
    assert r["status"] == "ok" and r["source"] == "llm" and r["tools"] == []
    system = m.calls[0][0][0]["content"]
    assert "Neha Rao" in system and "Bengaluru North" in system and "8:00 AM" in system


def test_answers_use_live_lane_data(lane):
    def check(messages, tools):
        cars = tool_result(messages)["cars"]
        assert cars[0]["car"] and cars[0]["chance_late"].endswith("%")
        return say(f"The {cars[0]['car']} is most at risk ({cars[0]['chance_late']}).")
    a, _ = bot(call("get_lane_overview"), check)
    r = a.chat(NEHA, lane, "BN", "which cars will be late?", None)
    assert "most at risk" in r["reply"] and r["tools"] == [{"name": "get_lane_overview", "ok": True, "error": None}]


def test_follow_ups_keep_context(lane):
    a, m = bot(call("explain_car", car="Creta"), say("The Creta waits on QuickSpares pads."),
               call("what_if_move", car="Creta", technician="Divya"), say("Moving it to Divya helps."))
    r1 = a.chat(NEHA, lane, "BN", "why is the Creta at risk?", None)
    a.chat(NEHA, lane, "BN", "what if we move it to Divya?", r1["conversation_id"])
    sent = m.calls[2][0]
    assert any(x["role"] == "user" and "Creta" in x["content"] for x in sent)
    assert any(x["role"] == "assistant" and "QuickSpares" in (x["content"] or "") for x in sent), "earlier answers stay in history"
    assert "Creta" in sent[0]["content"], "the car being discussed is named in the system prompt"
    assert not any(x["role"] == "tool" and x["name"] == "explain_car" for x in sent), "finished turns' tool results are dropped to save tokens"
    assert "Creta" in sent[0]["content"], "the car in focus is in the system prompt"
    sim = tool_result(m.calls[3][0])
    assert sim["simulation_only"] and sim["from"] == "Meena" and "Divya" in sim["to"]


def test_what_ifs_change_nothing(lane):
    before = lane.state()["kpis"]
    a, _ = bot(call("what_if_move", car="Creta", technician="Divya"), call("what_if_part_delay", car="Creta", new_time="1 PM"),
               call("what_if_technician_leaves", technician="Arjun", leave_at="2 PM"), call("preview_better_plan"), say("ok"))
    r = a.chat(NEHA, lane, "BN", "try some what-ifs", None)
    assert all(t["ok"] for t in r["tools"]), r["tools"]
    assert lane.state()["kpis"] == before


def test_ambiguous_and_unknown_names_are_explained(lane):
    a, m = bot(call("explain_car", car="Ferrari"), say("No Ferrari today."))
    r = a.chat(NEHA, lane, "BN", "why is the Ferrari late?", None)
    assert r["tools"][0]["ok"] is False and "No car" in r["tools"][0]["error"]


def test_changes_wait_for_a_manager(lane):
    a, _ = bot(call("propose_move", car="Creta", technician="Divya"), say("Press Apply to move it."))
    r = a.chat(NEHA, lane, "BN", "move the creta to divya", None)
    assert len(r["pending_actions"]) == 1 and lane.world.tech_of("ro-51004") == "meena"
    aid = r["pending_actions"][0]["id"]
    with pytest.raises(ai.ActionError) as e:
        a.actions.confirm(aid, SANA, lane)
    assert e.value.status == 403
    with pytest.raises(ai.ActionError) as e:
        a.actions.confirm(aid, JOEL, lane)
    assert e.value.status == 404  # another store can't see it
    done = a.actions.confirm(aid, NEHA, lane)
    assert done.status == "applied" and lane.world.tech_of("ro-51004") == "divya"
    assert lane.log[0].by == "Neha Rao"
    with pytest.raises(ai.ActionError) as e:
        a.actions.confirm(aid, NEHA, lane)
    assert e.value.status == 409


def test_assistant_can_undo_moves_made_by_hand(lane):
    a, _ = bot(call("propose_undo_hand_moves"), say("Nothing to undo."))
    r = a.chat(NEHA, lane, "BN", "go back to the optimised plan", None)
    assert r["tools"][0]["ok"] is False and not r["pending_actions"]

    planned = {t: list(q) for t, q in lane.world.plan.items()}
    lane.move_job("ro-51004", "divya")
    a, _ = bot(call("propose_undo_hand_moves"), say("Press Apply to put the Creta back."))
    r = a.chat(NEHA, lane, "BN", "undo my moves", None)
    assert len(r["pending_actions"]) == 1 and lane.world.tech_of("ro-51004") == "divya", "nothing changes before Apply"
    done = a.actions.confirm(r["pending_actions"][0]["id"], NEHA, lane)
    assert done.status == "applied" and lane.world.plan == planned


def test_recommendation_that_went_stale_is_refused(lane):
    a, _ = bot(call("propose_recommendation", number=1), say("Ready."))
    r = a.chat(NEHA, lane, "BN", "do the first fix", None)
    lane.replan()  # the day changes before the manager presses Apply
    with pytest.raises(ai.ActionError) as e:
        a.actions.confirm(r["pending_actions"][0]["id"], NEHA, lane)
    assert "no longer recommended" in str(e.value) or "already" in str(e.value)


def test_roles_decide_which_tools_the_model_sees(lane):
    a, m = bot(say("ok"), say("ok"), call("propose_better_plan"), say("A manager must approve that."))
    a.chat(MEENA, lane, "BN", "hi", None)
    tech_tools = {t["function"]["name"] for t in m.calls[0][1]}
    assert "get_bay_status" in tech_tools and not any(n.startswith(("what_if", "propose", "preview")) for n in tech_tools)
    a.chat(SANA, lane, "BN", "hi", None)
    viewer_tools = {t["function"]["name"] for t in m.calls[1][1]}
    assert "what_if_move" in viewer_tools and not any(n.startswith("propose") for n in viewer_tools)
    r = a.chat(SANA, lane, "BN", "apply a better plan", None)
    assert r["tools"][0]["ok"] is False and r["pending_actions"] == []


def test_no_model_falls_back_to_labelled_rules(lane):
    a = ai.create(AISettings(provider="none"))
    r = a.chat(NEHA, lane, "BN", "Why is the Creta at risk?", None)
    assert r["status"] == "model_unavailable" and r["source"] == "rules" and "Creta" in r["reply"]
    assert a.conversations.get(r["conversation_id"], NEHA).messages == []


def test_bad_arguments_and_step_limit(lane):
    a, _ = bot(call("explain_car"), say("Which car?"))
    r = a.chat(NEHA, lane, "BN", "explain", None)
    assert "Invalid arguments" in r["tools"][0]["error"]
    a, _ = bot(*[call("nope")] * 6)
    r = a.chat(NEHA, lane, "BN", "loop", None)
    assert len(r["tools"]) == 6 and "more steps" in r["reply"]


# ---------------- the time budget for one answer (hosted on Vercel, a request is stopped after 60 seconds)
def test_turn_budget_comes_from_settings():
    assert AISettings().turn_budget_s == 40
    assert AISettings.from_env({"FORESIGHT_AI_TURN_BUDGET": "12"}).turn_budget_s == 12


def test_no_time_left_gives_the_built_in_answer(lane):
    m = FakeModel(say("never asked"))
    a = ai.create(AISettings(api_key="x", turn_budget_s=0), m)
    r = a.chat(NEHA, lane, "BN", "which cars are at risk?", None)
    assert r["status"] == "model_unavailable" and r["source"] == "rules" and r["reply"]
    assert "longer than Foresight allows" in r["note"] and m.calls == []


def test_running_out_of_time_mid_answer_stops_before_the_next_tool(lane, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(agent_mod, "_now", lambda: clock[0])

    def slow(messages, tools):
        clock[0] = 41.0  # the model took 41 seconds to ask for tools
        return ModelTurn(None, [ToolCall("c1", "explain_car", {"car": "Creta"}), ToolCall("c2", "get_lane_overview", {})])
    a, m = bot(slow, say("never asked"))
    r = a.chat(NEHA, lane, "BN", "why is the Creta late?", None)
    assert r["source"] == "rules" and "longer than Foresight allows" in r["note"]
    assert r["tools"] == [] and len(m.calls) == 1, "no tool runs once the budget is used up"
    conv = a.conversations.get(r["conversation_id"], NEHA)
    assert not any(x["role"] == "tool" or x.get("tool_calls") for x in conv.messages), "no half-finished tool calls kept"


def test_the_model_is_given_the_deadline(lane, monkeypatch):
    monkeypatch.setattr(agent_mod, "_now", lambda: 100.0)
    seen = []

    class Model(FakeModel):
        def chat(self, messages, tools, deadline=None):
            seen.append(deadline)
            return say("Hi!")
    ai.create(AISettings(api_key="x", turn_budget_s=30), Model()).chat(NEHA, lane, "BN", "hi", None)
    assert seen == [130.0]


# ---------------- provider over HTTP (mocked)
def provider(handler, **kw):
    p = OpenAICompatibleProvider(AISettings(base_url="https://llm.test/v1", api_key="k", **kw), httpx.Client(transport=httpx.MockTransport(handler)))
    p._sleep = lambda s: None
    return p


TOOLS = [{"type": "function", "function": {"name": "get_lane_overview", "description": "", "parameters": {"type": "object", "properties": {}}}}]


def test_provider_reads_tool_calls():
    def h(req):
        assert req.headers["authorization"] == "Bearer k"
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "1", "type": "function", "function": {"name": "get_lane_overview", "arguments": "{}"}}]}}]})
    assert provider(h).chat([], TOOLS).tool_calls[0].name == "get_lane_overview"


def test_provider_accepts_json_text_only_for_offered_tools():
    ok = provider(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": '{"name": "get_lane_overview", "arguments": {}}'}}]}))
    assert ok.chat([], TOOLS).tool_calls
    bad = provider(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": '{"name": "drop_tables"}'}}]}))
    assert bad.chat([], TOOLS).tool_calls == []


@pytest.mark.parametrize("code,word", [(429, "limit"), (401, "API key"), (503, "error (503)")])
def test_provider_errors_are_honest(code, word):
    with pytest.raises(ModelUnavailable) as e:
        provider(lambda r: httpx.Response(code)).chat([], [])
    assert word in str(e.value)


def test_rate_limit_waits_then_uses_the_smaller_model():
    seen = []
    def h(req):
        model = json.loads(req.content)["model"]
        seen.append(model)
        if model == "big":
            return httpx.Response(429, headers={"retry-after": "3"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})
    turn = provider(h, model="big", fallback_model="small").chat([], [])
    assert turn.content == "hello" and seen == ["big", "big", "small"]


def test_gpt_oss_gets_low_reasoning_effort():
    def sent_for(model):
        got = {}
        def h(req):
            got.update(json.loads(req.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        provider(h, model=model, reasoning_effort="low").chat([], [])
        return got
    assert sent_for("openai/gpt-oss-120b")["reasoning_effort"] == "low"
    assert "reasoning_effort" not in sent_for("qwen2.5:7b-instruct")


def test_rules_explain_the_app(lane):
    from app.assistant.rules import ask_rules
    assert "Optimise today's plan" in ask_rules(lane, "explain how this website works")["reply"]


def test_settings_presets():
    assert AISettings.from_env({"FORESIGHT_AI_PRESET": "ollama"}).configured
    assert not AISettings.from_env({"FORESIGHT_AI_PRESET": "groq"}).configured
    assert AISettings.from_env({"FORESIGHT_AI_PRESET": "groq", "FORESIGHT_AI_API_KEY": "gsk"}).configured


# ---------------- through the HTTP API
def test_chat_and_apply_over_http(monkeypatch):
    from app import main
    fake = FakeModel(call("propose_better_plan"), say("Ready for you to apply."))
    monkeypatch.setattr(main, "assistant", ai.create(AISettings(api_key="x"), fake))
    c = TestClient(main.app)
    c.post("/api/auth/demo/neha")
    c.post("/api/day/sample")
    r = c.post("/api/chat", json={"message": "make today better"}).json()
    aid = r["pending_actions"][0]["id"]
    v = TestClient(main.app)
    v.post("/api/auth/demo/sana")
    assert v.post(f"/api/assistant/actions/{aid}/confirm").status_code == 403
    out = c.post(f"/api/assistant/actions/{aid}/confirm").json()
    assert out["action"]["status"] == "applied" and out["state"]["log"][0]["by"] == "Neha Rao"
    assert c.post("/api/chat", json={"message": "x" * 2001}).status_code == 422


def test_apply_and_conversations_work_across_server_copies(db):
    """Hosted, each request can reach a different copy of the server: the Apply button and the conversation
    are kept in the database, and two clicks on the same button apply it only once."""
    day = Lane(db=db, store_id="s01", learned=stores._learned)
    one = ai.create(AISettings(api_key="x"), FakeModel(call("propose_move", car="Creta", technician="Divya"),
                                                       say("Press Apply to move it.")), db=db)
    r = one.chat(NEHA, day, "BN", "move the creta to divya", None)
    aid, cid = r["pending_actions"][0]["id"], r["conversation_id"]

    two = ai.create(AISettings(api_key="x"), FakeModel(say("It's in Divya's bay now.")), db=db)
    same_day = Lane(db=db, store_id="s01", learned=stores._learned)
    done = two.actions.confirm(aid, NEHA, same_day)
    assert done.status == "applied" and same_day.world.tech_of("ro-51004") == "divya"
    with pytest.raises(ai.ActionError) as e:
        one.actions.confirm(aid, NEHA, day)
    assert e.value.status == 409, "the first copy can't apply it a second time"

    follow_up = two.chat(NEHA, same_day, "BN", "and where is it now?", cid)
    assert follow_up["conversation_id"] == cid
    history = [m["content"] for m in two.conversations.get(cid, NEHA).messages if m["role"] == "user"]
    assert history == ["move the creta to divya", "and where is it now?"]
    assert two.conversations.get(cid, SANA).id != cid, "someone else can't pick up Neha's conversation"


def test_the_backup_model_is_ready_with_only_an_api_key():
    """As on the hosted site, where the key is the only assistant setting."""
    s = AISettings.from_env({"FORESIGHT_AI_API_KEY": "k"})
    assert (s.model, s.fallback_model) == ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
    assert AISettings.from_env({"FORESIGHT_AI_PRESET": "groq"}).fallback_model == "openai/gpt-oss-20b"
    assert AISettings.from_env({"FORESIGHT_AI_PRESET": "ollama"}).fallback_model is None
    assert AISettings.from_env({"FORESIGHT_AI_BASE_URL": "http://localhost:1234/v1"}).fallback_model is None
    assert AISettings.from_env({"FORESIGHT_AI_FALLBACK_MODEL": ""}).fallback_model is None


def test_provider_caps_each_call_to_the_time_left():
    import time
    seen = []

    def h(req):
        seen.append(req.extensions["timeout"]["read"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    provider(h).chat([], TOOLS, deadline=time.monotonic() + 10)
    assert 0 < seen[0] <= 10


def test_provider_does_not_start_a_call_it_cannot_finish():
    import time

    def h(req):
        raise AssertionError("no request should be sent")
    with pytest.raises(ModelUnavailable, match="too long"):
        provider(h).chat([], TOOLS, deadline=time.monotonic() + 1)


def test_provider_skips_the_rate_limit_wait_when_time_is_short():
    import time
    models, slept = [], []

    def h(req):
        models.append(json.loads(req.content)["model"])
        if len(models) == 1:
            return httpx.Response(429, headers={"retry-after": "5"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    p = provider(h, model="big", fallback_model="small")
    p._sleep = slept.append
    assert p.chat([], TOOLS, deadline=time.monotonic() + 6).content == "ok"
    assert slept == [] and models == ["big", "small"], "no time to wait 5 s, so the smaller model answers straight away"


def test_a_what_if_move_shows_what_apply_then_does(lane):
    a, _ = bot(call("what_if_move", car="Creta", technician="Divya"), call("propose_move", car="Creta", technician="Divya"),
               say("Ready to apply."))
    from app.engine.optimise import best_slot
    slot = best_slot(lane.world, "ro-51004", "divya")
    r = a.chat(NEHA, lane, "BN", "what if the Creta goes to Divya? set it up", None)
    a.actions.confirm(r["pending_actions"][0]["id"], NEHA, lane)
    assert lane.world.plan["divya"].index("ro-51004") == slot
