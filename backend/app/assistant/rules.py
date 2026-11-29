"""Built-in answers for when no language model is connected.

These keyword rules answer the common questions from the same lane tools. The
reply is always labelled so nobody mistakes it for the language model.
"""
from __future__ import annotations

import re

from ..lane import Lane
from ..timeutil import fmt


def find_job(lane: Lane, text: str) -> str | None:
    t = text.lower()
    for jid, j in lane.world.jobs.items():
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


def ask_rules(lane: Lane, message: str) -> dict:
    t = message.lower()
    if re.search(r"how (does|do) .*work|how (this|it|foresight) .*works|explain .*(site|website|app|foresight|dashboard)|what (is|does) (this|foresight)|how (to|do i|can i) use|^help\W*$|what can you do", t):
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
        e = lane.explain(jid)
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


