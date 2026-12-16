"""The tools Ask Foresight can call on a store's lane.

Descriptions are written for the model: when to use each tool and what it
returns. Times go in and out as clock strings ("2:30 PM"), which small models
handle far better than float hours.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from ..engine.history import SISTER_STORE
from ..engine.optimise import Action, apply, best_slot, eligible, full_replan
from ..engine.simulate import forecast
from ..lane import Lane
from ..models import JOB_TYPES
from ..timeutil import fmt, parse_time
from .core import PendingActions, Registry, ToolContext, ToolError


# ---------------------------------------------------------------- arguments
class NoArgs(BaseModel):
    pass


class CarArg(BaseModel):
    car: str = Field(..., min_length=1, max_length=60, description="Car model, customer name, RO number or job id, e.g. 'Creta' or 'Mrs. Rao'.")


class LimitArg(BaseModel):
    limit: int = Field(10, ge=1, le=40)


class TechLeaves(BaseModel):
    technician: str = Field(..., min_length=1, max_length=40, description="Technician name or bay, e.g. 'Arjun' or 'Bay 3'.")
    leave_at: str = Field(..., max_length=20, description="Clock time like '2 PM' or '14:00'.")


class CarTech(BaseModel):
    car: str = Field(..., min_length=1, max_length=60)
    technician: str = Field(..., min_length=1, max_length=40)


class PartDelay(BaseModel):
    car: str = Field(..., min_length=1, max_length=60)
    new_time: str = Field(..., max_length=20, description="When the part will now arrive, e.g. '1:30 PM'.")


class RecNumber(BaseModel):
    number: int = Field(..., ge=1, le=20, description="1-based number from get_recommendations.")


# ---------------------------------------------------------------- helpers
_TITLE = re.compile(r"^(mr|mrs|ms|dr)\.?\s*")


def resolve_job(lane: Lane, text: str, bay: list[str] | None = None) -> str:
    """The car someone means. With `bay`, only those cars can be found."""
    t = text.strip().lower()
    jobs = lane.world.jobs if bay is None else {j: lane.world.jobs[j] for j in bay}
    if t in jobs:
        return t
    hits = []
    for jid, j in jobs.items():
        if j.status in ("cancelled", "no_show"):
            continue
        name = _TITLE.sub("", j.customer.lower())
        if t in (j.car.lower(), j.ro_number.lower(), j.customer.lower(), name) or j.car.lower() in t or j.ro_number.lower() in t or (name and name in t):
            hits.append(jid)
    if not hits and bay is not None:
        raise ToolError(f"No car in this technician's bay matches '{text}'. They can only see their own bay; "
                        "a service manager can look up other cars.")
    if not hits:
        raise ToolError(f"No car on today's schedule matches '{text}'. Use get_lane_overview to see every car.")
    if len(hits) > 1:
        opts = "; ".join(f"{jobs[j].car} for {jobs[j].customer} ({jobs[j].ro_number})" for j in hits)
        raise ToolError(f"'{text}' matches more than one car: {opts}. Ask the user which one.")
    return hits[0]


def _car(ctx: ToolContext, text: str) -> str:
    """The car someone means, among those they may see."""
    return resolve_job(ctx.lane, text, None if ctx.sees_all else list(ctx.day()["jobs"]))


def resolve_tech(lane: Lane, text: str) -> str:
    t = text.strip().lower()
    for tid, tech in lane.world.techs.items():
        if t in (tid, tech.name.lower(), tech.bay.lower()) or tech.name.lower() in t or tech.bay.lower() in t:
            return tid
    names = ", ".join(f"{x.name} ({x.bay})" for x in lane.world.techs.values())
    raise ToolError(f"No technician matches '{text}'. Technicians today: {names}.")


def _time(s: str) -> float:
    try:
        v = parse_time(s)
    except (ValueError, TypeError) as e:
        raise ToolError(f"'{s}' is not a time. Use something like '2 PM' or '14:30'.") from e
    if not 6 <= v <= 23:
        raise ToolError("Give a time during the working day.")
    return v


def _pct(p: float) -> str:
    return f"{round(p * 100)}%"


def _car_line(lane: Lane, jid: str, f: dict) -> dict:
    j, t = lane.world.jobs[jid], lane.world.techs[f["tech"]]
    return {"car": j.car, "customer": j.customer, "ro": j.ro_number, "work": JOB_TYPES[j.type]["label"], "bay": t.bay,
            "technician": t.name, "promised": fmt(j.promised), "likely_ready": fmt(f["p50"]),
            "ready_80pct_by": fmt(f["p80"]), "chance_late": _pct(f["p_late"]), "status": j.status.replace("_", " "),
            "customer_already_told": jid in lane.notified}


# ---------------------------------------------------------------- registry
def preview_plan(L: Lane) -> dict[str, Any]:
    """Run the optimiser on a copy of today and say what it would change. Nothing on the lane changes."""
    with L.lock:
        new, changes, _ = full_replan(L.world)
        f = forecast(new, n=600)
        w = L.world
        moves = [f"{w.jobs[j].car}: {w.techs[w.tech_of(j)].name} → {new.techs[t].name}"
                 for t, q in new.plan.items() for j in q if w.tech_of(j) != t]
        transfers = [f"Get the {w.jobs[c['action']['job_id']].car}'s {w.jobs[c['action']['job_id']].part.name} from the {SISTER_STORE}"
                     for c in changes if c["action"]["kind"] == "transfer"]
        reorders = [f"Re-order {w.techs[c['action']['to_tech']].bay} for the {w.jobs[c['action']['job_id']].car}"
                    for c in changes if c["action"]["kind"] == "move" and c["action"]["from_tech"] == c["action"]["to_tech"]]
        def k(fc):
            return {"expected_late": fc["expected_late"], "p_all_on_time": fc["p_all_on_time"], "blocked_hours": fc["expected_blocked_hours"]}
        return {"changes": moves + transfers + reorders, "before": k(L.fc), "after": k(f)}


def build(actions: PendingActions) -> Registry:
    r = Registry()

    @r.tool("get_lane_overview", "Start here for questions about today. Workshop time, headline numbers and every car with its bay, technician, promised time, likely ready time and chance of being late.", NoArgs)
    def overview(ctx: ToolContext, a):
        L, day = ctx.lane, ctx.day()
        k = day["kpis"]
        cars = sorted((_car_line(L, j, f) for j, f in day["forecast"]["jobs"].items()), key=lambda c: -int(c["chance_late"][:-1]))
        scope = {} if ctx.sees_all else {"scope": "Only this technician's own bay. Every number here is about their cars, not the whole workshop."}
        return {**scope, "workshop_time": fmt(L.world.clock), "cars_at_risk_25pct_plus": k["at_risk"], "cars_scheduled": k["scheduled"],
                "expected_late_pickups": round(k["expected_late"], 1), "bay_hours_lost_to_parts": round(k["blocked_hours"], 1),
                "chance_every_car_on_time": _pct(k["p_all_on_time"]), "autopilot_on": L.autopilot, "cars": cars,
                "moved_by_hand_since_foresight_planned": [m["car"] for m in day["hand_moves"]],
                "data": "sample dealership data; risks come from 1,000 simulated days"}

    @r.tool("get_dealership_overview", "For an admin: every workshop of the dealership side by side, with each one's cars today, cars at risk, bays, workshop time and service managers. Use it for any question about another workshop, or about all of them. The other tools see only the workshop that is open.", NoArgs, level="dealership")
    def dealership(ctx: ToolContext, a):
        d = ctx.dealership
        if d is None or d.overview is None:
            raise ToolError("The dealership's other workshops can't be looked up here.")
        return {"workshops": [{
                    "workshop": w["name"], "open_on_this_screen": w["name"] == d.open, "cars_today": w["cars"],
                    "cars_at_risk_25pct_plus": w["at_risk"], "chance_every_car_on_time": _pct(w["p_all_on_time"]) if w["scheduled"] else None,
                    "bays": w["bays"], "workshop_time": fmt(w["clock"]), "service_managers": w["managers"],
                    "technicians_who_can_sign_in": w["technicians"]} for w in d.overview()],
                "note": f"For one car, bay or plan in a workshop other than {d.open}, they need to open that workshop first."}

    @r.tool("find_car", "Look up a car by model, customer, RO number or plate-like text. Use when the user names a car you haven't looked up yet.", CarArg)
    def find_car(ctx, a: CarArg):
        jid = _car(ctx, a.car)
        ctx.conversation.focus["car"] = ctx.lane.world.jobs[jid].car
        j = ctx.lane.world.jobs[jid]
        return {"job_id": jid, "car": j.car, "customer": j.customer, "ro": j.ro_number, "status": j.status}

    @r.tool("explain_car", "Why one car is or isn't at risk: likely and 80%-sure ready times, chance of being late, the reasons, and every decision Foresight made about it today.", CarArg)
    def explain(ctx, a: CarArg):
        jid = _car(ctx, a.car)
        e = ctx.lane.explain(jid) if ctx.sees_all else ctx.lane.bay_explain(jid, ctx.user.tech_id)
        ctx.conversation.focus["car"] = ctx.lane.world.jobs[jid].car
        for key in ("promised", "p50", "p80"):
            if key in e:
                e[key] = fmt(e[key])
        if "p_late" in e:
            e["chance_late"] = _pct(e.pop("p_late"))
        e["likely_ready"], e["ready_80pct_by"] = e.pop("p50", None), e.pop("p80", None)
        return e

    @r.tool("get_recommendations", "The fixes Foresight currently recommends, numbered, each already tested in simulation, with the car's risk before and after.", NoArgs, "workshop")
    def recs(ctx, a):
        s = ctx.lane.state()
        return {"recommendations": [{"number": i + 1, "what": x["title"], "why": x["why"], "car_risk_now": _pct(x["risk_before"]),
                                     "car_risk_after": _pct(x["risk_after"]), "late_pickups_reduced_by": round(x["late_reduction"], 2)}
                                    for i, x in enumerate(s["recommendations"])],
                "note": "Empty means nothing would lower today's risk right now."}

    @r.tool("get_bay_status", "Each bay: technician, EV certification, shift end, the car being worked on, the queue in order, and expected hours the bay sits blocked waiting for parts.", NoArgs)
    def bays(ctx, a):
        L, out = ctx.lane, []
        for tid, q in ctx.day()["plan"].items():
            t = L.world.techs[tid]
            cur = next((L.world.jobs[j].car for j in q if L.world.jobs[j].status == "in_progress"), None)
            queue = [{"car": L.world.jobs[j].car, "starts": fmt(L.fc["jobs"][j]["plan_start"]), "ready": fmt(L.fc["jobs"][j]["plan_end"]),
                      "chance_late": _pct(L.fc["jobs"][j]["p_late"])} for j in q if L.world.jobs[j].status == "scheduled" and j in L.fc["jobs"]]
            out.append({"bay": t.bay, "technician": t.name, "ev_certified": t.ev_certified, "shift_ends": fmt(t.shift_end),
                        "working_on": cur, "queue": queue, "blocked_hours_waiting_for_parts": round(sum(L.fc["idle"].get(tid, [])) / 2, 1)})
        return {"bays": out}

    @r.tool("get_learned_patterns", "What Foresight learned from the dealership's history: each technician's speed per job type (1.00x = book time, higher is slower), supplier on-time rates and no-show rates.", NoArgs, "workshop")
    def learned(ctx, a):
        s = ctx.lane.learned_summary()
        techs = {}
        for tid, row in s["fingerprint"].items():
            name = ctx.lane.world.techs[tid].name if tid in ctx.lane.world.techs else tid
            techs[name] = {JOB_TYPES[jt]["label"]: f"{v['mean']:.2f}x over {v['n']} jobs" for jt, v in row.items() if v}
        return {"technician_speed": techs,
                "suppliers": {k: {"on_time": _pct(v["on_time"]), "typical_delay_h": round(v["median"], 2), "jobs": v["n"]} for k, v in s["suppliers"].items()},
                "no_show_rate": {"before 9:30 AM": _pct(s["no_show"]["before_930"]), "after 9:30 AM": _pct(s["no_show"]["after_930"])},
                "history_size": s["counts"]}

    @r.tool("get_activity_log", "What happened today, newest first: events, and every action by the forecast, dispatch, parts and customer agents or a person.", LimitArg, "workshop")
    def activity(ctx, a: LimitArg):
        return {"log": [{"time": fmt(e.time), "who": e.by or e.agent, "agent": e.agent, "what": e.text} for e in ctx.lane.log[: a.limit]]}

    @r.tool("what_if_technician_leaves", "Simulation only: a technician leaves early. Returns late pickups now vs if they leave, the cars hurt most, and how a re-plan would recover.", TechLeaves, "simulate")
    def wi_leave(ctx, a: TechLeaves):
        res = ctx.lane.what_if(resolve_tech(ctx.lane, a.technician), _time(a.leave_at))
        res["leave_at"] = fmt(res["leave_at"])
        # counts of cars, not shares: label them so the model doesn't read 0.65 as 65%
        for k, label in (("late_now", "expected_late_pickups_now"), ("late_if", "expected_late_pickups_if_they_leave"),
                         ("late_after_replan", "expected_late_pickups_after_replan")):
            res[label] = f"{res.pop(k):.1f} cars (average number of cars that miss their promised time)"
        for w in res["worse"]:
            w["before"], w["after"] = _pct(w["before"]), _pct(w["after"])
        res["simulation_only"] = True
        return res

    @r.tool("what_if_move", "Simulation only: move a car that hasn't started to another technician, in the best place in their queue. Returns the car's chance of being late and the whole day's expected late pickups, before and after.", CarTech, "simulate")
    def wi_move(ctx, a: CarTech):
        L = ctx.lane
        jid, tid = resolve_job(L, a.car), resolve_tech(L, a.technician)
        w, j = L.world, L.world.jobs[jid]
        if w.locked(jid):
            raise ToolError(f"The {j.car} is already being worked on, so it stays in its bay.")
        if not eligible(w, jid, tid):
            raise ToolError(f"The {j.car} needs an EV-certified technician, and {w.techs[tid].name} isn't one.")
        frm = w.tech_of(jid)
        if frm == tid:
            raise ToolError(f"The {j.car} is already with {w.techs[tid].name}.")
        pos = best_slot(w, jid, tid)  # the same place Apply would put it
        f = forecast(apply(w, Action("move", jid, frm, tid, pos)), n=600)
        hurt = [{"car": w.jobs[x].car, "now": _pct(L.fc["jobs"][x]["p_late"]), "after": _pct(v["p_late"])}
                for x, v in f["jobs"].items() if x != jid and x in L.fc["jobs"] and v["p_late"] - L.fc["jobs"][x]["p_late"] > 0.08]
        return {"simulation_only": True, "car": j.car, "from": w.techs[frm].name, "to": f"{w.techs[tid].name} ({w.techs[tid].bay})",
                "car_chance_late": {"now": _pct(L.fc["jobs"][jid]["p_late"]), "after": _pct(f["jobs"][jid]["p_late"])},
                "car_likely_ready": {"now": fmt(L.fc["jobs"][jid]["p50"]), "after": fmt(f["jobs"][jid]["p50"])},
                "expected_late_pickups": {"now": round(L.fc["expected_late"], 1), "after": round(f["expected_late"], 1)},
                "other_cars_made_worse": hurt}

    @r.tool("what_if_part_delay", "Simulation only: a car's part arrives at a different time. Returns its likely ready time and chance of being late, before and after.", PartDelay, "simulate")
    def wi_part(ctx, a: PartDelay):
        L = ctx.lane
        jid = resolve_job(L, a.car)
        j = L.world.jobs[jid]
        if j.part is None:
            raise ToolError(f"The {j.car} isn't waiting for a part.")
        at = _time(a.new_time)
        w = L.world.copy()
        w.jobs[jid].part.eta, w.jobs[jid].part.confirmed = at, True
        f = forecast(w, n=600)
        return {"simulation_only": True, "car": j.car, "part": j.part.name, "supplier": j.part.vendor,
                "part_due": {"now": fmt(j.part.eta), "what_if": fmt(at)},
                "car_likely_ready": {"now": fmt(L.fc["jobs"][jid]["p50"]), "what_if": fmt(f["jobs"][jid]["p50"])},
                "car_chance_late": {"now": _pct(L.fc["jobs"][jid]["p_late"]), "what_if": _pct(f["jobs"][jid]["p_late"])},
                "promised": fmt(j.promised), "expected_late_pickups": {"now": round(L.fc["expected_late"], 1), "what_if": round(f["expected_late"], 1)},
                "sister_store_has_it": j.part.sister_available, "sister_store": SISTER_STORE}

    @r.tool("preview_better_plan", "Simulation only: run the full optimiser (OR-Tools CP-SAT, then refine in simulation) and report what it would change and the effect. Takes a few seconds.", NoArgs, "simulate")
    def preview(ctx, a):
        p = preview_plan(ctx.lane)
        return {"simulation_only": True, "changes": p["changes"] or ["no change: today's plan is already the best found"],
                "expected_late_pickups": {"now": round(p["before"]["expected_late"], 1), "after": round(p["after"]["expected_late"], 1)},
                "chance_every_car_on_time": {"now": _pct(p["before"]["p_all_on_time"]), "after": _pct(p["after"]["p_all_on_time"])},
                "bay_hours_lost_to_parts": {"now": round(p["before"]["blocked_hours"], 1), "after": round(p["after"]["blocked_hours"], 1)}}

    @r.tool("propose_better_plan", "Put an 'Apply' button in front of the manager to re-plan the whole day with the optimiser. Nothing changes until they press it. Use after preview_better_plan when they want it.", NoArgs, "change")
    def p_plan(ctx, a):
        act = ctx.actions.create(ctx.user, "replan", {}, "Re-plan today with the optimiser")
        return {"pending_action": act.public(), "note": "Waiting for the manager to press Apply. Say that nothing has changed yet."}

    @r.tool("propose_recommendation", "Put an 'Apply' button for one of the current recommendations (by number from get_recommendations). Nothing changes until the manager presses it.", RecNumber, "change")
    def p_rec(ctx, a: RecNumber):
        recs = ctx.lane.state()["recommendations"]
        if a.number > len(recs):
            raise ToolError(f"There are only {len(recs)} recommendations right now.")
        rec = recs[a.number - 1]
        act = ctx.actions.create(ctx.user, "recommendation", {"action": rec["action"]}, rec["title"])
        return {"pending_action": act.public(), "note": "Waiting for the manager to press Apply."}

    @r.tool("propose_move", "Put an 'Apply' button to move a car that hasn't started to another technician. Nothing changes until the manager presses it. Usually after what_if_move.", CarTech, "change")
    def p_move(ctx, a: CarTech):
        L = ctx.lane
        jid, tid = resolve_job(L, a.car), resolve_tech(L, a.technician)
        if L.world.locked(jid):
            raise ToolError(f"The {L.world.jobs[jid].car} is already being worked on.")
        if not eligible(L.world, jid, tid):
            raise ToolError(f"The {L.world.jobs[jid].car} needs an EV-certified technician.")
        act = ctx.actions.create(ctx.user, "move", {"job_id": jid, "tech_id": tid},
                                 f"Move the {L.world.jobs[jid].car} to {L.world.techs[tid].name} ({L.world.techs[tid].bay})")
        return {"pending_action": act.public(), "note": "Waiting for the manager to press Apply."}

    @r.tool("propose_undo_hand_moves", "Put an 'Apply' button that undoes the cars the manager moved by hand, putting them back where Foresight last planned them. Use when they want to go back to Foresight's plan or the optimised plan after moving cars themselves. Nothing changes until they press it.", NoArgs, "change")
    def p_undo(ctx, a):
        cars = [ctx.lane.world.jobs[j].car for j in ctx.lane._hand_moved()]
        if not cars:
            raise ToolError("No cars have been moved by hand since Foresight last planned the day, so there is nothing to undo.")
        act = ctx.actions.create(ctx.user, "undo_moves", {}, f"Undo moves made by hand ({', '.join(cars)})")
        return {"pending_action": act.public(), "cars": cars, "note": "Waiting for the manager to press Apply."}

    # ---------------- what Apply does
    @actions.executor("undo_moves")
    def x_undo(lane: Lane, p):
        lane.undo_hand_moves()
        return f"Moved back. Expected late pickups now {lane.fc['expected_late']:.1f}."

    @actions.executor("replan")
    def x_plan(lane: Lane, p):
        lane.replan()
        return f"Re-planned. Expected late pickups now {lane.fc['expected_late']:.1f}."

    @actions.executor("recommendation")
    def x_rec(lane: Lane, p):
        recs = lane.state()["recommendations"]
        idx = next((i for i, x in enumerate(recs) if x["action"] == p["action"]), None)
        if idx is None:
            raise ToolError("That fix is no longer recommended because the day has changed. Ask again for current fixes.")
        lane.apply_recommendation(idx)
        return f"Done. Expected late pickups now {lane.fc['expected_late']:.1f}."

    @actions.executor("move")
    def x_move(lane: Lane, p):
        lane.move_job(p["job_id"], p["tech_id"])
        return f"Moved. Expected late pickups now {lane.fc['expected_late']:.1f}."

    return r
