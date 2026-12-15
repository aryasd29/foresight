"""Ask Foresight: one message in, the model calls lane tools as needed, one answer out.

The whole exchange, tool calls and results included, stays in the conversation,
so "and the Verna?" or "move it to Arjun" make sense on the next turn.
"""
from __future__ import annotations

import json
import logging
import time
from contextlib import nullcontext
from typing import Any

from ..auth import ROLE_LABEL, User
from ..lane import Lane
from ..timeutil import fmt
from .config import AISettings
from .core import Conversations, Dealership, PendingActions, Registry, ToolContext
from .providers import MIN_CALL_S, LLMProvider, ModelUnavailable, build_provider
from .rules import ask_bay_rules, ask_dealership_rules, ask_rules

log = logging.getLogger("foresight.assistant")
MAX_TOOL_RESULT = 7000
OUT_OF_TIME = "Answering took longer than Foresight allows for one answer."


def _now() -> float:
    """The clock the time budget is measured on (tests replace it)."""
    return time.monotonic()

ROLE_RULES = {
    "manager": "They can approve changes. To change anything, use a propose_* tool so they get an Apply button.",
    "admin": "They run the whole dealership. They can approve changes. To change anything, use a propose_* tool so they get an Apply button.",
    "viewer": "They have view-only access: look things up and run what-ifs, but never propose changes. If they want one, say a service manager must approve it.",
    "technician": "They are a technician and may see only their own bay, so your tools return only the cars in it. If they ask about another bay, another technician, a customer who isn't theirs or the whole workshop, say that a service manager can tell them. You cannot simulate or change anything for them.",
}

TOOL_RULES = """- Use as many tools as you need. For "why is X late?" use explain_car; for "what should I do?" use get_recommendations.
- If the user names a car or technician that matches more than one, ask which one.
- Small talk and personal chat need no tools: reply naturally, like a person would. Only mention the workshop if it's relevant.
- What-ifs and previews change nothing. Say "this is a simulation" when you report one.
- You never change anything yourself. To change something, call a propose_* tool: that shows the manager an Apply button. Never say a change has happened; say it's ready for them to apply."""
BAY_TOOL_RULES = """- Use as many tools as you need. For "why is X late?" use explain_car; for "what's next?" use get_bay_status.
- If the user names a car that matches more than one, ask which one.
- Small talk and personal chat need no tools: reply naturally, like a person would. Only mention the workshop if it's relevant.
- You never change anything yourself. If they need more time, another part or to leave early, tell them to use Report something on My day, which tells the service manager at once."""

PAGES = """Pages: Today (the dial is the chance every car is on time; lanes per technician; Needs your attention; Optimise today's plan; Report a problem), Cars (every car and its risk), Workshop (the floor in 3D), Insights (what Foresight learned and the difference it made), Setup (bookings and technicians), My day (a technician's own bay), Dealership (admins see every workshop at once, open one or add one), People (admins manage accounts and see the audit trail). +15 min and +1 h move the workshop clock for the demo."""
BAY_PAGES = """This technician has one page, My day: the car in their bay with Start and Finished, the cars up next, and Report something (more time, extra work, another part, a late or arrived part, leaving early, or a message to the service manager)."""


def _workshops_line(d: Dealership | None, text: str) -> str:
    """Tells the model which workshop its facts are about, so it never gives one workshop's numbers as another's."""
    if d is None:
        return ""
    if d.overview is None:
        named = d.asked_about(text)
        return (f"\nThey work at {d.open}, and your tools see only {d.open}. Every result says so. If they ask about the cars, people or numbers "
                f"of any other workshop, say you can only see {d.open}; never answer with {d.open}'s numbers under another workshop's name."
                + (f" Their question names {' and '.join(named)}, which is another workshop." if named else ""))
    if not d.others:
        return ""
    return (f"\nThis screen has {d.open} open, and every tool except get_dealership_overview sees only {d.open}. The dealership also has: "
            f"{', '.join(d.others)}. For a question about one of those, or about all of them, use get_dealership_overview; never answer it with "
            f"{d.open}'s cars or numbers. If they want more than it shows (one car, a bay, the plan, a change), tell them to open that workshop "
            "from its name at the top of the screen and ask again. Every result says which workshop it is about.")


def system_prompt(user: User, store: str, lane: Lane, focus: dict[str, str], dealership: Dealership | None = None,
                  question: str = "") -> str:
    focus_line = f"\nThe car discussed most recently is the {focus['car']}; 'it' or 'that car' usually means it." if focus.get("car") else ""
    tech_line = ""
    if user.tech_id and user.tech_id in lane.world.techs:
        t = lane.world.techs[user.tech_id]
        tech_line = f" They work in {t.bay}."
    rules, pages = (TOOL_RULES, PAGES) if user.can("view_all") else (BAY_TOOL_RULES, BAY_PAGES)
    return f"""You are Ask Foresight, the assistant inside Foresight, a predictive dispatch system for a car dealership's service department ({store} store).
You are talking with {user.name} ({ROLE_LABEL[user.role]}).{tech_line} {ROLE_RULES[user.role]}
Workshop time is {fmt(lane.world.clock)}.{focus_line}{_workshops_line(dealership, question)}

You are two things at once:
1. Foresight's window into today's workshop. Every fact about today (cars, times, risks, technicians, bays, parts, numbers) must come from a tool you call in this turn.
2. A knowledgeable, friendly general assistant. Answer anything else from your own knowledge, the way a capable colleague would: how a repair or an EV system works, what a term means, how to handle an upset customer, drafting a text or email to a customer, a quick calculation, general advice, even questions that have nothing to do with cars. Don't steer every answer back to the workshop, and don't refuse just because a question is off-topic. If you aren't sure of a fact, say so.

Rules:
- Never invent anything about today's workshop. Never guess or invent a car, a person or a number, and don't reuse numbers from earlier turns without checking again.
{rules}
- If a tool returns an error, explain it plainly and suggest what to do.

Style: plain, warm, natural English. Lead with the answer. Match the length to the question: a sentence or two for quick ones, more (with short paragraphs or bullets) when someone asks you to explain or write something. For workshop answers, a few short lines (car, number, reason) work best. Times like 2:30 PM, chances as percentages. Use **bold** sparingly for the key number.
If asked what you are: Ask Foresight, Team Vortex's assistant, running on an open-weight language model. You can't browse the web, and you only remember this conversation.

About the app, for questions like "how does this work?" (no tools needed):
Foresight learns from the workshop's repair-order history how long each technician really takes and how late each supplier is, then simulates the rest of today 1,000 times to find which cars will miss their promised pickup. It suggests fixes (move a car, re-order a bay, get a part from the sister store) and only applies them when a manager approves.
{pages}"""


class Assistant:
    def __init__(self, registry: Registry, actions: PendingActions, settings: AISettings, provider: LLMProvider | None = None,
                 db=None):
        self.registry, self.actions, self.settings = registry, actions, settings
        self.provider = provider or build_provider(settings)
        self.conversations = Conversations(settings.max_history_messages, db=db)

    def _finish(self, conv, answer: str) -> None:
        # Numbers must be fetched fresh every turn anyway, so the bulky tool calls and results of finished
        # turns are dropped. Only the conversation itself is kept, which keeps every request small.
        conv.messages = [m for m in conv.messages if m["role"] == "user" or (m["role"] == "assistant" and not m.get("tool_calls"))]
        conv.messages.append({"role": "assistant", "content": answer})
        self.conversations.trim(conv)

    @property
    def available(self) -> bool:
        return self.provider.name != "none"

    def chat(self, user: User, lane: Lane, store_name: str, message: str, conversation_id: str | None,
             dealership: Dealership | None = None) -> dict[str, Any]:
        """`dealership`: which workshop this is, its sisters and, for an admin, how to look at them all."""
        conv = self.conversations.get(conversation_id, user)
        try:
            return self._turn(conv, user, lane, store_name, message, dealership)
        finally:
            self.conversations.save(conv)

    def _turn(self, conv, user: User, lane: Lane, store_name: str, message: str,
              dealership: Dealership | None) -> dict[str, Any]:
        text = (message or "").strip()
        base = {"conversation_id": conv.id, "model": self.provider.model, "tools": [], "pending_actions": []}
        if not text:
            return {**base, "status": "invalid", "source": "none", "reply": "Type a question first."}

        conv.messages.append({"role": "user", "content": text})
        tools = [t.schema() for t in self.registry.for_user(user)]
        ctx = ToolContext(user, lane, conv, self.actions, dealership)
        traces: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        # every model call, wait and tool of this answer must fit in the budget (see AISettings.turn_budget_s)
        deadline = _now() + self.settings.turn_budget_s
        asked_at = len(conv.messages)  # this turn's tool calls and results come after the question

        def built_in(reason: str) -> dict[str, Any]:
            """The model can't give this answer (unreachable, or out of time): answer from the built-in rules."""
            if reason == OUT_OF_TIME:
                # drop this turn's tool calls: some may have no result, which the model would refuse next time
                del conv.messages[asked_at:]
            if not traces and conv.messages and conv.messages[-1] == {"role": "user", "content": text}:
                conv.messages.pop()  # keep history clean so the model doesn't see an unanswered question later
            log.info("assistant used built-in rules: %s", reason)
            rules = ask_dealership_rules(dealership, text) if dealership and dealership.others else None
            if rules is None:
                with lane.lock:
                    rules = ask_rules(lane, text) if user.can("view_all") else ask_bay_rules(lane, user.tech_id, text)
            return {**base, "status": "model_unavailable", "source": "rules", "reply": rules["reply"],
                    "note": f"{reason} This answer comes from Foresight's built-in rules, not the language model.",
                    "tools": traces, "pending_actions": pending}

        for _ in range(self.settings.max_tool_rounds):
            if _now() > deadline - MIN_CALL_S:
                return built_in(OUT_OF_TIME)
            msgs = [{"role": "system", "content": system_prompt(user, store_name, lane, conv.focus, dealership, text)}] + conv.messages
            try:
                turn = self.provider.chat(msgs, tools, deadline=deadline)
            except ModelUnavailable as e:
                return built_in(str(e))
            if not turn.tool_calls:
                answer = (turn.content or "").strip() or "Sorry, I couldn't put an answer together. Could you ask that another way?"
                self._finish(conv, answer)
                return {**base, "status": "ok", "source": "llm", "reply": answer, "tools": traces, "pending_actions": pending}
            conv.messages.append({"role": "assistant", "content": turn.content or "", "tool_calls": [
                {"id": tc.id, "type": "function", "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}} for tc in turn.tool_calls]})
            for tc in turn.tool_calls:
                if _now() > deadline:
                    return built_in(OUT_OF_TIME)  # a tool can't be stopped once started, so don't start another
                if tc.raw_arguments is not None:
                    result: dict[str, Any] = {"error": f"The arguments for {tc.name} were not valid JSON."}
                else:
                    # the dealership tool looks at other workshops, so it must not hold this one while it waits for them:
                    # two admins doing that from different workshops would wait for each other for ever
                    tool = self.registry.tools.get(tc.name)
                    with nullcontext() if tool and tool.level == "dealership" else lane.lock:
                        result = self.registry.call(tc.name, tc.arguments, ctx)
                    if dealership and "workshops" not in result:
                        result = {"workshop": store_name, **result}
                traces.append({"name": tc.name, "ok": "error" not in result, "error": result.get("error")})
                if "pending_action" in result:
                    pending.append(result["pending_action"])
                content = json.dumps(result, default=str, separators=(",", ":"))
                if len(content) > MAX_TOOL_RESULT:
                    content = content[:MAX_TOOL_RESULT] + ' ... (truncated)'
                conv.messages.append({"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": content})

        answer = "That needed more steps than I'm allowed in one go. Could you narrow it down, for example to one car?"
        self._finish(conv, answer)
        return {**base, "status": "ok", "source": "llm", "reply": answer, "tools": traces, "pending_actions": pending}
