"""Built-in answers for when no language model is connected.

These keyword rules answer the common questions from the same lane tools. The
reply is always labelled so nobody mistakes it for the language model.
"""
from __future__ import annotations

import re

from ..lane import Lane
from ..timeutil import fmt
from .core import Dealership


def find_job(lane: Lane, text: str, bay: list[str] | None = None) -> str | None:
    t = text.lower()
    for jid, j in lane.world.jobs.items():
        if bay is not None and jid not in bay:
            continue
        name = re.sub(r"^(mr|mrs|ms|dr)\.?\s*", "", j.customer.lower())
        if j.car.lower() in t or (name and name in t) or j.ro_number.lower() in t:
            return jid
    return None


def find_tech(lane: Lane, text: str) -> str | None:
    t = text.lower()
    for tid, tech in lane.world.techs.items():
        if tech.name.lower() in t or tid in t or tech.bay.lower() in t:
            return tid
    return None


HELP = (
    "Foresight predicts which cars will miss their promised pickup and helps fix that before it happens.\n\n"
    "- **Today**: the dial is the chance every car is on time. Below it are the lanes (one per technician) and **Needs your attention** with one-click fixes.\n"
    "- **Optimise today's plan** finds a better plan and shows the before and after numbers before you apply it.\n"
    "- **Report a problem** when a part is late, a car walks in or a job runs over; Foresight re-forecasts at once.\n"
    "- **Cars**, **Workshop** (3D) and **Insights** show the same day in different ways.\n"
    "- Ask me about a car (\"Why is the Creta at risk?\"), what to do next, or a what-if (\"What if Ravi leaves at 3 PM?\")."
)


BAY_HELP = (
    "Foresight plans the workshop's day and works out which cars might miss their promised pickup.\n\n"
    "- **My day** shows the car in your bay and the ones up next. Press **Start** and **Finished** as you go, and the plan follows you.\n"
    "- **Report something** when a job needs more time or another part, you find extra work, or you have to leave early. Your service manager is told at once.\n"
    "- Ask me what's next in your bay, or why one of your cars is at risk."
)


def _asks_how_it_works(t: str) -> bool:
    return bool(re.search(r"how (does|do) .*work|how (this|it|foresight) .*works|explain .*(site|website|app|foresight|dashboard)|what (is|does) (this|foresight)|how (to|do i|can i) use|^help\W*$|what can you do", t))


def _about_car(e: dict) -> dict:
    if "factors" not in e or "p_late" not in e:
        return {"reply": e["summary"], "source": "rules"}
    lines = [f"**{e['car']}** · {e['customer']} · {e['type']} in {e['bay']} with {e['technician']}.",
             f"Promised {fmt(e['promised'])}. Most likely ready {fmt(e['p50'])}, 80% likely by {fmt(e['p80'])}. "
             f"Chance of missing the promise: **{round(e['p_late'] * 100)}%**."]
    lines += [f"- {f}" for f in e["factors"]]
    if e["decisions"]:
        lines.append("Decisions today:")
        lines += [f"- {d}" for d in e["decisions"]]
    return {"reply": "\n".join(lines), "source": "rules"}


def ask_bay_rules(lane: Lane, tech_id: str | None, message: str) -> dict:
    """The built-in answers for a technician, who may see only their own bay."""
    t = message.lower()
    if _asks_how_it_works(t):
        return {"reply": BAY_HELP, "source": "rules"}
    day = lane.bay_state(tech_id)
    if not day["technicians"]:
        return {"reply": "Your account isn't linked to a bay on today's roster. Ask your admin to link it in People.", "source": "rules"}
    jobs, fc = day["jobs"], day["forecast"]["jobs"]
    if re.search(r"what if|\b(leave|leaving|go home|sick)\b", t):
        return {"reply": "Only a service manager can try out a what-if. If you have to leave early, press **Report something** on "
                         "My day and choose **I have to leave early**; your manager is told at once.", "source": "rules"}
    if find_tech(lane, message) not in (None, tech_id):
        return {"reply": "I can only tell you about your own bay. Your service manager can see everyone's.", "source": "rules"}
    if jid := find_job(lane, message, list(jobs)):
        return _about_car(lane.bay_explain(jid, tech_id))

    def line(j: str) -> str:
        return (f"{jobs[j]['car']} ({jobs[j]['label']}), promised {fmt(jobs[j]['promised'])}: "
                f"**{round(fc[j]['p_late'] * 100)}%** chance of being late")
    left = [j for j in jobs if jobs[j]["status"] in ("scheduled", "in_progress") and j in fc]
    if not left:
        return {"reply": "There are no cars left in your bay today.", "source": "rules"}
    if re.search(r"risk|late|worst|danger", t):
        return {"reply": "Your cars, most at risk first:\n" + "\n".join(
            f"- {line(j)}" for j in sorted(left, key=lambda j: -fc[j]["p_late"])), "source": "rules"}
    if re.search(r"next|queue|today|my (bay|day|cars?|list|work|jobs?)|start|schedule", t):
        now = [j for j in left if jobs[j]["status"] == "in_progress"]
        nxt = [j for j in left if jobs[j]["status"] == "scheduled"]
        lines = [f"In your bay now: the {line(j)}." for j in now]
        if nxt:
            lines += ["Up next:"] + [f"{i + 1}. {fmt(fc[j]['plan_start'])}: {line(j)}" for i, j in enumerate(nxt)]
        return {"reply": "\n".join(lines), "source": "rules"}
    return {"reply": "I can answer about the cars in your own bay: what's next, which are at risk, or one car by name "
                     f"(\"Why is the {jobs[left[0]]['car']} at risk?\"). For anything else in the workshop, ask your service manager.",
            "source": "rules"}


def ask_dealership_rules(d: Dealership, message: str) -> dict | None:
    """A question about another workshop, or all of them. None when it is about the open one, so its cars are never
    passed off as another workshop's."""
    t = message.lower()
    named = d.asked_about(message)
    if d.overview is None:  # everyone but an admin sees one workshop
        return {"reply": f"I can only see {d.open}, where you work, so I can't tell you about {' or '.join(named)}. Your admin "
                         "can see every workshop.", "source": "rules"} if named else None
    if not named and not re.search(r"\b(every|each|other|another|which) workshop\b|\bworkshops\b|\bdealership\b", t):
        return None
    lines = []
    for w in d.overview():
        if named and w["name"] not in named and w["name"].lower() not in t:
            continue
        late = f"**{w['at_risk']}** of {w['cars']} cars at risk" if w["cars"] else "no cars booked"
        lines.append(f"- **{w['name']}**: {late}. Service manager: {', '.join(w['managers']) or 'none yet'}.")
    return {"reply": "\n".join(lines) + f"\n\nThis screen has {d.open} open. To ask about another workshop's cars, open it from "
                     "the name at the top of the page.", "source": "rules"}


def ask_rules(lane: Lane, message: str) -> dict:
    t = message.lower()
    if _asks_how_it_works(t):
        return {"reply": HELP, "source": "rules"}
    tid = find_tech(lane, message)
    if tid and re.search(r"what if|leave|leaves|goes home|off at|sick", t):
        m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
        at = 15.0
        if m:
            at = int(m.group(1)) + (int(m.group(2)) / 60 if m.group(2) else 0)
            if m.group(3) == "pm" and at < 12:
                at += 12
            elif not m.group(3) and at < 8:
                at += 12
        r = lane.what_if(tid, at)
        lines = [f"If **{r['tech']}** leaves at {fmt(r['leave_at'])}, expected late pickups go from "
                 f"{r['late_now']:.1f} to **{r['late_if']:.1f}**."]
        if r["worse"]:
            lines.append("Most affected: " + ", ".join(f"{w['car']} ({round(w['before'] * 100)}% → {round(w['after'] * 100)}%)" for w in r["worse"]) + ".")
        if r["fixes"]:
            lines.append(f"Re-planning would bring it back to {r['late_after_replan']:.1f}, mainly if we " + " and ".join(r["fixes"][:2]) + ".")
        lines.append("_Nothing has been changed. This is a what-if._")
        return {"reply": "\n\n".join(lines), "source": "rules"}
    jid = find_job(lane, message)
    if jid:
        return _about_car(lane.explain(jid))
    if re.search(r"risk|late|worst|danger", t):
        top = sorted(lane.fc["jobs"].items(), key=lambda x: -x[1]["p_late"])[:4]
        return {"reply": "Most at risk right now:\n" + "\n".join(
            f"- {lane.world.jobs[j].car}, promised {fmt(lane.world.jobs[j].promised)}: **{round(f['p_late'] * 100)}%**" for j, f in top),
            "source": "rules"}
    if re.search(r"recommend|suggest|should i|what can", t):
        recs = lane.state()["recommendations"]
        if not recs:
            return {"reply": "Nothing would lower today's risk right now. Foresight re-checks after every change.", "source": "rules"}
        return {"reply": "Recommended now:\n" + "\n".join(f"{i + 1}. {r['title']} ({r['why']})" for i, r in enumerate(recs)), "source": "rules"}
    if re.search(r"idle|block|wait", t):
        rows = sorted(((lane.world.techs[k], sum(v) / 2) for k, v in lane.fc["idle"].items()), key=lambda x: -x[1])
        return {"reply": f"Expected bay time blocked waiting for parts: **{lane.fc['expected_blocked_hours']:.1f} h**.\n" + "\n".join(
            f"- {t.bay} ({t.name}): {h:.1f} h" for t, h in rows if h > 0.05), "source": "rules"}
    return {"reply": 'Ask about a car or customer ("Why is the Creta at risk?"), the riskiest pickups, what to do next, '
                     'blocked bays, or a what-if such as "What if Ravi leaves at 3 PM?"', "source": "rules"}


