"""Vectorised Monte Carlo simulation of a service-lane day.

Each technician works through their bay's queue in order. A job starts when
the technician is free, the car is in, and its parts have arrived. Durations,
parts delays and no-shows are drawn from the learned historical distributions.

Bays are independent of each other, so the day is simulated bay by bay and
results are cached per bay. Changing one bay's queue only re-simulates that bay,
which is what makes searching hundreds of candidate plans fast.

Common random numbers: every job owns a fixed block of random numbers, keyed
by its id, so two plans are compared on the same "luck" and differences come
from the plan, not from noise.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np

from ..models import DAY_START, Job, Technician
from .history import SISTER_STORE, Learned

TOMORROW = 30.0
N_BUCKETS = 22  # half hours from 8:00 to 19:00
LATE_GRACE = 0.05
EV_RESERVE_COST = 0.08  # per booked hour of non-EV work in an EV-certified bay

_uniform_cache: dict[tuple[str, int, int], np.ndarray] = {}


def uniforms(job_id: str, n: int, salt: int) -> np.ndarray:
    key = (job_id, n, salt)
    u = _uniform_cache.get(key)
    if u is None:
        seed = int(hashlib.sha256(f"{job_id}:{salt}".encode()).hexdigest()[:12], 16)
        u = np.random.default_rng(seed).random((n, 3))
        _uniform_cache[key] = u
    return u


@dataclass
class BayResult:
    start: dict[str, np.ndarray]
    end: dict[str, np.ndarray]
    late: dict[str, np.ndarray]
    no_show: dict[str, np.ndarray]
    late_count: np.ndarray
    wait: np.ndarray
    late_hours: np.ndarray
    urgent_late: np.ndarray
    buckets: np.ndarray | None = None

    def score(self) -> np.ndarray:
        return self.late_count + 0.35 * self.wait + 0.15 * self.late_hours + 2.0 * self.urgent_late


@dataclass
class World:
    """Everything the simulator needs to know about the day at a point in time."""

    clock: float
    techs: dict[str, Technician]
    jobs: dict[str, Job]
    plan: dict[str, list[str]]
    learned: Learned
    _cache: dict = field(default_factory=dict, repr=False)

    def copy(self) -> "World":
        # The cache is shared: its keys include everything that affects a bay,
        # so candidate plans built from this world can reuse each other's results.
        if len(self._cache) > 20000:
            self._cache.clear()
        return World(
            clock=self.clock,
            techs={k: v.model_copy() for k, v in self.techs.items()},
            jobs={k: v.model_copy(deep=True) for k, v in self.jobs.items()},
            plan={k: list(v) for k, v in self.plan.items()},
            learned=self.learned,
            _cache=self._cache,
        )

    def tech_of(self, job_id: str) -> str | None:
        for t, q in self.plan.items():
            if job_id in q:
                return t
        return None

    def locked(self, job_id: str) -> bool:
        return self.jobs[job_id].status in ("in_progress", "done")


def _part_signature(job: Job) -> tuple:
    p = job.part
    return (job.type, job.book_hours, job.appointment, job.promised, job.urgent,
            job.status, job.extra_hours, job.fixed_start, job.actual_end, job.arrived,
            None if p is None else (p.eta, p.source, p.confirmed, p.vendor))


def _part_ready(p, u: np.ndarray, L: Learned) -> np.ndarray:
    """When the part is in the workshop, per simulated day: a confirmed time is nearly certain,
    otherwise the supplier's real delivery history decides."""
    if p.confirmed:
        delay = 0.25 * u[:, 2]
    else:
        arr = L.delay_samples(SISTER_STORE if p.source == "sister" else p.vendor)
        delay = arr[np.minimum((u[:, 2] * len(arr)).astype(int), len(arr) - 1)]
    return p.eta + delay


def simulate_bay(world: World, tech_id: str, n: int, salt: int, median: bool = False, buckets: bool = False) -> BayResult:
    tech_sig = world.techs[tech_id].model_dump_json()
    key = (tech_id, tuple(world.plan[tech_id]), tuple(_part_signature(world.jobs[j]) for j in world.plan[tech_id]),
           tech_sig, world.clock, n, salt, median, buckets)
    hit = world._cache.get(key)
    if hit is not None:
        return hit

    tech = world.techs[tech_id]
    L = world.learned
    clock = world.clock
    size = 1 if median else n
    free = np.full(size, max(DAY_START, tech.shift_start))
    late_count = np.zeros(size)
    wait = np.zeros(size)
    late_hours = np.zeros(size)
    urgent_late = np.zeros(size)
    bk = np.zeros(N_BUCKETS) if buckets else None
    starts, ends, lates, noshows = {}, {}, {}, {}

    for jid in world.plan[tech_id]:
        job = world.jobs[jid]
        u = np.full((1, 3), 0.5) if median else uniforms(jid, n, salt)
        hours = job.book_hours + job.extra_hours

        if job.status == "done":
            start = np.full(size, job.fixed_start)
            end = np.full(size, job.actual_end)
            ns = np.zeros(size, dtype=bool)
        else:
            ratios = L.ratio_samples(tech_id, job.type)
            ratio = ratios[np.minimum((u[:, 1] * len(ratios)).astype(int), len(ratios) - 1)]
            if job.status == "in_progress":
                start = np.full(size, job.fixed_start)
                end = np.maximum(start + hours * ratio, clock + 0.1)
                ns = np.zeros(size, dtype=bool)
                p = job.part
                if p is not None and job.fixed_start is not None and p.eta > job.fixed_start:
                    # a part found to be needed after work started: the car waits on the lift for it,
                    # then needs about a quarter of the job's time to finish
                    ready = np.maximum(_part_ready(p, u, L), clock)
                    end = np.maximum(end, ready + 0.25 * hours * ratio)
            else:
                if median or job.arrived or clock >= job.appointment:
                    ns = np.zeros(size, dtype=bool)
                else:
                    ns = u[:, 0] < L.no_show_rate(job.appointment)
                ready = np.full(size, job.appointment)
                if job.part is not None:
                    ready = np.maximum(ready, _part_ready(job.part, u, L))
                ready = np.maximum(ready, clock)
                car_in = np.maximum.reduce([free, np.full(size, job.appointment), np.full(size, clock)])
                start = np.maximum(free, ready)
                over = start >= tech.shift_end
                blocked = np.where(over | ns, 0.0, np.maximum(start - car_in, 0.0))
                wait += blocked
                if bk is not None:
                    for k in range(N_BUCKETS):
                        s0 = DAY_START + k / 2
                        ov = np.clip(np.minimum(start, s0 + 0.5) - np.maximum(car_in, s0), 0, 0.5)
                        bk[k] += float((np.where(over | ns, 0, ov) / 0.5).sum())
                end = start + hours * ratio
                end = np.where(over | (end > tech.shift_end + 0.5), TOMORROW, end)

        late = (end > job.promised + LATE_GRACE) & ~ns
        late_count += late
        late_hours += np.where(late, np.minimum(end - job.promised, 6.0), 0.0)
        if job.urgent:
            urgent_late += late
        free = np.where(ns, free, np.where(end >= TOMORROW, tech.shift_end, end))
        starts[jid], ends[jid], lates[jid], noshows[jid] = start, end, late, ns

    res = BayResult(starts, ends, lates, noshows, late_count, wait, late_hours, urgent_late,
                    None if bk is None else bk / size)
    world._cache[key] = res
    return res


def objective(world: World, n: int = 250, salt: int = 2) -> dict:
    """Mean cost of a plan across simulated days (lower is better)."""
    score = 0.0
    late = 0.0
    wait = 0.0
    late_by: dict[str, float] = {}
    for t in world.techs:
        r = simulate_bay(world, t, n, salt)
        score += float(r.score().mean())
        if world.techs[t].ev_certified:
            # keep scarce EV-certified capacity free for EV work and walk-ins
            score += EV_RESERVE_COST * sum(world.jobs[j].book_hours for j in world.plan[t]
                                           if world.jobs[j].status == "scheduled" and world.jobs[j].type != "ev")
        late += float(r.late_count.mean())
        wait += float(r.wait.mean())
        for jid, arr in r.late.items():
            late_by[jid] = float(arr.mean())
    return {"score": score, "late": late, "wait": wait, "late_by": late_by}


def forecast(world: World, n: int = 1000, salt: int = 1, only: list[str] | None = None) -> dict:
    """The rest of the day for every bay, or just the technicians in `only`. Bays are independent and cached,
    so part of a day that has already been forecast costs almost nothing."""
    jobs = {}
    total_late = np.zeros(n)
    exp_wait = 0.0
    idle = {}
    for t in world.techs if only is None else only:
        r = simulate_bay(world, t, n, salt, buckets=True)
        m = simulate_bay(world, t, n, salt, median=True)
        total_late += r.late_count
        exp_wait += float(r.wait.mean())
        idle[t] = [round(float(x), 3) for x in r.buckets]
        for jid in world.plan[t]:
            shown = ~r.no_show[jid]
            ends = r.end[jid][shown] if shown.any() else r.end[jid]
            jobs[jid] = {
                "tech": t,
                "p_late": round(float(r.late[jid].mean()), 3),
                "p_no_show": round(float(r.no_show[jid].mean()), 3),
                "p50": round(float(np.quantile(ends, 0.5)), 3),
                "p80": round(float(np.quantile(ends, 0.8)), 3),
                "plan_start": round(float(m.start[jid][0]), 3),
                "plan_end": round(float(m.end[jid][0]), 3),
            }
    return {
        "jobs": jobs,
        "expected_late": round(float(total_late.mean()), 3),
        "expected_blocked_hours": round(exp_wait, 3),
        "p_all_on_time": round(float((total_late == 0).mean()), 3),
        "idle": idle,
        "runs": n,
    }
