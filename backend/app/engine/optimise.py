"""Dispatch optimisation.

Two layers work together:

1. ``cp_sat_replan`` uses Google OR-Tools CP-SAT to rebuild the whole lane:
   which technician gets each job and in what order, respecting EV
   certification, shifts, arrival and parts-ready times, and minimising
   weighted lateness with conservative (70th percentile) durations.
2. ``local_search`` then improves the plan *under uncertainty*: every single
   move, re-sequence and sister-store part transfer is scored by Monte Carlo
   simulation, and the best one is applied until nothing helps.

A CP-SAT plan is only adopted if the Monte Carlo objective says it is better
than the current plan, so the deterministic solver never overrides what the
simulation knows about risk.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from ortools.sat.python import cp_model

from ..models import JOB_TYPES
from .history import SISTER_STORE
from .simulate import EV_RESERVE_COST, World, objective, simulate_bay

SISTER_LEAD = 1.25  # hours for a transfer from the sister store
MIN_GAIN_APPLY = 0.08
MIN_GAIN_RECOMMEND = 0.06


@dataclass(frozen=True)
class Action:
    kind: str  # "move" | "transfer"
    job_id: str
    from_tech: str | None = None
    to_tech: str | None = None
    position: int | None = None

    def to_dict(self) -> dict:
        return {"kind": self.kind, "job_id": self.job_id, "from_tech": self.from_tech,
                "to_tech": self.to_tech, "position": self.position}

    @staticmethod
    def from_dict(d: dict) -> "Action":
        return Action(d["kind"], d["job_id"], d.get("from_tech"), d.get("to_tech"), d.get("position"))


def eligible(world: World, job_id: str, tech_id: str) -> bool:
    job = world.jobs[job_id]
    if JOB_TYPES.get(job.type, {}).get("needs_ev") and not world.techs[tech_id].ev_certified:
        return False
    return True


def candidates(world: World) -> list[Action]:
    out: list[Action] = []
    for t, queue in world.plan.items():
        for i, jid in enumerate(queue):
            if world.locked(jid):
                continue
            for t2, q2 in world.plan.items():
                if not eligible(world, jid, t2):
                    continue
                n_locked = sum(1 for x in q2 if world.locked(x))
                length = len(q2) - 1 if t2 == t else len(q2)
                for pos in range(n_locked, length + 1):
                    if t2 == t and pos == i:
                        continue
                    out.append(Action("move", jid, t, t2, pos))
    for t, queue in world.plan.items():
        for jid in queue:
            job = world.jobs[jid]
            p = job.part
            if (p and p.source == "vendor" and p.sister_available and not world.locked(jid)
                    and max(world.clock, 8.0) + SISTER_LEAD <= p.eta + 0.75):
                # worth trying when the transfer lands no more than 45 min after the
                # supplier's promise: it trades a small delay for a reliable delivery
                out.append(Action("transfer", jid))
    return out


def apply(world: World, a: Action) -> World:
    w = world.copy()
    if a.kind == "move":
        w.plan[a.from_tech] = [x for x in w.plan[a.from_tech] if x != a.job_id]
        w.plan[a.to_tech].insert(a.position, a.job_id)
    elif a.kind == "transfer":
        p = w.jobs[a.job_id].part
        p.source = "sister"
        p.confirmed = False
        p.eta = max(world.clock, 8.0) + SISTER_LEAD
    return w


def best_slot(world: World, job_id: str, tech_id: str) -> int:
    """Where in a technician's queue a car does the day the least harm, when someone moves it there without
    saying where. Every place after the cars already being worked on is tried in simulation; on a tie the car
    goes further back, so it never passes an earlier booking for nothing."""
    queue = [j for j in world.plan[tech_id] if j != job_id]
    first = sum(1 for j in queue if world.locked(j))
    frm = world.tech_of(job_id)
    cost = {pos: objective(apply(world, Action("move", job_id, frm, tech_id, pos)))["score"]
            for pos in range(first, len(queue) + 1)}
    return min(cost, key=lambda pos: (round(cost[pos], 3), -pos))


def evaluate(world: World) -> tuple[dict, list[tuple[Action, dict, float]]]:
    base = objective(world)
    scored = []
    for a in candidates(world):
        o = objective(apply(world, a))
        scored.append((a, o, base["score"] - o["score"]))
    scored.sort(key=lambda x: -x[2])
    return base, scored


def _change(a: Action, base: dict, o: dict, gain: float) -> dict:
    return {
        "action": a.to_dict(),
        "gain": round(gain, 3),
        "risk_before": round(base["late_by"].get(a.job_id, 0.0), 3),
        "risk_after": round(o["late_by"].get(a.job_id, 0.0), 3),
        "late_reduction": round(base["late"] - o["late"], 3),
        "blocked_reduction": round(base["wait"] - o["wait"], 3),
    }


def recommend(world: World, k: int = 4) -> list[dict]:
    base, scored = evaluate(world)
    out, seen = [], set()
    for a, o, gain in scored:
        if gain < MIN_GAIN_RECOMMEND or a.job_id in seen:
            continue
        # never recommend something that makes the customer of the moved job worse off
        if o["late_by"].get(a.job_id, 0) - base["late_by"].get(a.job_id, 0) > 0.02:
            continue
        seen.add(a.job_id)
        out.append(_change(a, base, o, gain))
        if len(out) >= k:
            break
    return out


def local_search(world: World, steps: int = 6) -> tuple[World, list[dict]]:
    changes = []
    for _ in range(steps):
        base, scored = evaluate(world)
        if not scored or scored[0][2] < MIN_GAIN_APPLY:
            break
        a, o, gain = scored[0]
        changes.append(_change(a, base, o, gain))
        world = apply(world, a)
    return world, changes


# ---------------------------------------------------------------- CP-SAT
def cp_sat_replan(world: World, time_limit: float = 3.0) -> World | None:
    """Rebuild assignments and sequences with CP-SAT. Returns a new world or None."""
    L = world.learned
    m = cp_model.CpModel()
    base = 8.0
    to_min = lambda h: int(round((h - base) * 60))  # noqa: E731
    horizon = to_min(30)
    now = max(0, to_min(world.clock))

    movable = [j for q in world.plan.values() for j in q if not world.locked(j)]
    tech_ids = list(world.plan)
    intervals = {t: [] for t in tech_ids}
    obj = []
    cp_vars: dict[str, list] = {}

    # locked work stays where it is, using its most likely finish time
    for t in tech_ids:
        med = simulate_bay(world, t, 1, 0, median=True)
        for jid in world.plan[t]:
            if world.locked(jid):
                s, e = to_min(med.start[jid][0]), max(now, to_min(min(med.end[jid][0], 29)))
                if e > s:
                    intervals[t].append(m.NewIntervalVar(s, e - s, e, f"lock_{jid}"))

    for jid in movable:
        job = world.jobs[jid]
        ready = max(job.appointment, world.clock)
        if job.part is not None:
            p = job.part
            arr = L.delay_samples(SISTER_STORE if p.source == "sister" else p.vendor)
            ready = max(ready, p.eta + (0.1 if p.confirmed else float(np.quantile(arr, 0.7))))
        r = max(now, to_min(ready))
        e_j = m.NewIntVar(0, horizon, f"e_{jid}")
        pres = []
        for t in tech_ids:
            if not eligible(world, jid, t):
                continue
            ratio = float(np.quantile(L.ratio_samples(t, job.type), 0.7))
            d = max(1, int(round((job.book_hours + job.extra_hours) * ratio * 60)))
            x = m.NewBoolVar(f"x_{jid}_{t}")
            s = m.NewIntVar(r, horizon, f"s_{jid}_{t}")
            e = m.NewIntVar(r, horizon, f"end_{jid}_{t}")
            iv = m.NewOptionalIntervalVar(s, d, e, x, f"iv_{jid}_{t}")
            intervals[t].append(iv)
            m.Add(e_j == e).OnlyEnforceIf(x)
            over = m.NewIntVar(0, horizon, f"ot_{jid}_{t}")
            m.Add(over >= e - to_min(world.techs[t].shift_end)).OnlyEnforceIf(x)
            obj.append(8 * over)
            if world.tech_of(jid) != t:  # small cost for moving a job, to avoid churn
                obj.append(20 * x)
            if world.techs[t].ev_certified and job.type != "ev":  # keep EV capacity free
                obj.append(int(EV_RESERVE_COST * 60 * 4 * job.book_hours) * x)
            pres.append((t, x, s))
        m.AddExactlyOne([x for _, x, _ in pres])
        tard = m.NewIntVar(0, horizon, f"tard_{jid}")
        m.Add(tard >= e_j - to_min(job.promised))
        obj.append((6 if job.urgent else 2) * tard)
        obj.append(e_j)  # mild pressure to finish early, which leaves slack
        cp_vars[jid] = pres
    for t in tech_ids:
        m.AddNoOverlap(intervals[t])
    m.Minimize(sum(obj))

    solver = cp_model.CpSolver()
    # single worker + deterministic time budget: the same day always gives the same plan
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.max_deterministic_time = time_limit
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 1
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    new = world.copy()
    placed: dict[str, list[tuple[int, str]]] = {t: [] for t in tech_ids}
    for jid in movable:
        for t, x, s in cp_vars[jid]:
            if solver.Value(x):
                placed[t].append((solver.Value(s), jid))
    for t in tech_ids:
        locked = [j for j in world.plan[t] if world.locked(j)]
        new.plan[t] = locked + [j for _, j in sorted(placed[t])]
    return new


def full_replan(world: World) -> tuple[World, list[dict], dict]:
    """CP-SAT rebuild (kept only if simulation agrees) followed by local search."""
    info = {"cp_sat_used": False}
    before = objective(world)
    cp = cp_sat_replan(world)
    start = world
    if cp is not None:
        after = objective(cp)
        info["cp_sat_score"] = round(after["score"], 3)
        info["current_score"] = round(before["score"], 3)
        if after["score"] < before["score"] - MIN_GAIN_APPLY:
            start = cp
            info["cp_sat_used"] = True
    info["cp_world"] = start
    final, changes = local_search(start)
    return final, changes, info
