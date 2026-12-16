"""The service lane: today's state, the agents, disruptions and the comparison.

Agents
------
* Forecast agent  - simulates the rest of the day and keeps the risk picture current
* Dispatch agent  - re-plans bays and technicians (CP-SAT + Monte Carlo local search)
* Parts agent     - arranges sister-store transfers when a supplier is unreliable
* Customer agent  - texts customers early when a promised time is likely to slip

A second copy of the day, the *baseline*, receives the same disruptions but no
agent help (walk-ins go to the front of the first free bay and nothing is
re-planned). Comparing the two shows what Foresight is worth on this day.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

from .csvio import read_bookings, read_technicians, slug
from .db import Database
from .engine.history import SISTER_STORE, learn
from .engine.optimise import Action, apply, full_replan, local_search, recommend
from .engine.simulate import World, forecast, objective, simulate_bay
from .models import (JOB_TYPES, NOTE_KINDS, EventIn, Job, LogEntry, NewJob, NewTechnician, Notice, Part, Technician,
                     TechnicianUpdate)
from .timeutil import ceil_quarter, fmt

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "sample"
log = logging.getLogger("foresight.lane")
RISK_NOTIFY = 0.4
RISK_WATCH = 0.25
MAX_NOTICES = 300
MANAGERS = "managers"


class LaneError(ValueError):
    pass


def type_noun(t: str) -> str:
    return JOB_TYPES[t]["noun"]


class Lane:
    def __init__(self, history_dir: Path = DATA_DIR / "history", db: Database | None = None,
                 store_id: str | None = None, start: str = "sample", learned=None):
        """With `db` and `store_id` the day is kept in the database; without them it lives only in memory."""
        self.lock = threading.RLock()
        self.learned = learned or learn(history_dir)
        self.autopilot = True
        self.db, self.store_id = (db, store_id) if db is not None and store_id else (None, None)
        # which day this is for the workshop (it goes up each time a new day is loaded), and what of it is
        # already in the database: how many log entries, and each notification as last saved
        self.day_no = 0
        # goes up with every save; a copy of the server that sees a higher number in the database reloads
        self.rev = 0
        # called with (store_id, rev) once a change is saved, to tell every open screen
        self.on_saved = None
        self._logged = 0
        self._notices_saved: dict[int, str] = {}
        # the signed-in person whose request is being handled: stamped on log entries and notifications
        self.actor: str | None = None
        self.actor_id: str | None = None
        self.actor_tech: str | None = None
        self.actor_role: str | None = None
        # notifications for the people a change affects, and a number that changes with every change,
        # so open screens know to fetch the new state
        self.notices: list[Notice] = []
        self.notice_seq = 0
        self.version = int(time.time() * 1000)
        self._told: set[tuple[str, str]] = set()
        self._reloaded = False
        # The plan as Foresight last set it, and the cars a person has moved by hand since,
        # so those moves can be undone.
        self.foresight_plan: dict[str, list[str]] = {}
        self.hand_moves: list[str] = []
        # where today's bookings came from: "sample" (the made-up day every workshop starts with), "empty" or
        # "upload". The screens use it to say plainly when someone is looking at sample data.
        self.day_kind = "sample"
        if self.db and self._open_saved_day():
            return
        if start == "empty":
            self.load_empty()
        else:
            self.load_sample()
        self.save()

    # ------------------------------------------------------------------ saving
    def snapshot(self, with_rows: bool = True) -> dict:
        """The whole day as one document. `with_rows=False` leaves out the log and the notifications,
        which the database keeps as rows of their own."""
        def dump(w: World) -> dict:
            return {"clock": w.clock, "techs": [t.model_dump() for t in w.techs.values()],
                    "jobs": [j.model_dump() for j in w.jobs.values()], "plan": w.plan}
        d = {"version": 1, "autopilot": self.autopilot, "world": dump(self.world), "baseline": dump(self.baseline),
             "decisions": self.decisions, "notified": sorted(self.notified), "events": self.events,
             "foresight_plan": self.foresight_plan, "hand_moves": self.hand_moves, "notice_seq": self.notice_seq,
             "day_kind": self.day_kind}
        if with_rows:
            d["log"] = [e.model_dump() for e in self.log]
            d["notices"] = [n.model_dump() for n in self.notices]
        return d

    def restore(self, d: dict) -> None:
        def load(x: dict) -> World:
            return World(clock=x["clock"], techs={t["id"]: Technician(**t) for t in x["techs"]},
                         jobs={j["id"]: Job(**j) for j in x["jobs"]},
                         plan={k: list(v) for k, v in x["plan"].items()}, learned=self.learned)
        with self.lock:
            self.world, self.baseline = load(d["world"]), load(d["baseline"])
            self.autopilot = d.get("autopilot", True)
            self.log = [LogEntry(**e) for e in d.get("log", [])]
            self.decisions = d.get("decisions", {})
            self.notified = set(d.get("notified", []))
            self.events = d.get("events", [])
            self.last_changes = []
            self.foresight_plan = {t: list(q) for t, q in (d.get("foresight_plan") or self.world.plan).items()}
            self.hand_moves = list(d.get("hand_moves", []))
            self.notices = [Notice(**n) for n in d.get("notices", [])]
            self.notice_seq = d.get("notice_seq", max((n.id for n in self.notices), default=0))
            # days saved before day_kind existed: the first log entry says which day was loaded
            self.day_kind = d.get("day_kind") or ("sample" if self.log and self.log[-1].text.startswith("Loaded the sample day")
                                                  else "upload")
            self.fc = forecast(self.world)
            self.recs = recommend(self.world)

    def _open_saved_day(self) -> bool:
        row = self.db.one("SELECT day_no, state, rev FROM days WHERE store_id = ?", (self.store_id,))
        if row is None:
            return False
        try:
            d = json.loads(row["state"])
            day = (self.store_id, row["day_no"])
            d["log"] = [{"time": r["clock"], "agent": r["agent"], "text": r["text"], "job_ids": json.loads(r["job_ids"]),
                         "by": r["by"]} for r in self.db.all(
                "SELECT clock, agent, text, job_ids, by FROM activity WHERE store_id = ? AND day_no = ? ORDER BY id DESC",
                day)]
            d["notices"] = [json.loads(r["data"]) for r in self.db.all(
                "SELECT data FROM (SELECT id, data FROM notices WHERE store_id = ? AND day_no = ? ORDER BY id DESC"
                " LIMIT ?) AS recent ORDER BY id", (*day, MAX_NOTICES))]
            self.restore(d)
        except Exception:  # noqa: BLE001 - a damaged saved day must never stop the app
            log.exception("Could not open the saved day for %s; starting a fresh one.", self.store_id)
            return False
        self.day_no = row["day_no"]
        self.rev = self.version = row["rev"]
        self._logged = len(self.log)
        self._notices_saved = {n.id: n.model_dump_json() for n in self.notices}
        return True

    def save(self, day: bool = True) -> None:
        """Keep the day across restarts. The day, its new log entries and the notifications that changed are
        written in one transaction, so a crash leaves either the old save or the new one, never half of each.
        `day=False` saves only the log and notifications (marking notifications read changes nothing else)."""
        if not self.db:
            return
        with self.lock:
            new_log = self.log[: max(0, len(self.log) - self._logged)]
            changed = [(n, js) for n in self.notices if self._notices_saved.get(n.id) != (js := n.model_dump_json())]
            now = time.time()
            rev = self.rev + 1
            state = None
            if day:
                try:
                    state = json.dumps(self.snapshot(with_rows=False), allow_nan=False)
                except ValueError as e:  # never save a day that could not be opened again
                    raise LaneError("That change has a number Foresight can't use, so nothing was changed.") from e
            with self.db.transaction() as c:
                if day:
                    c.execute("INSERT INTO days (store_id, day_no, state, saved_at, rev) VALUES (?, ?, ?, ?, ?) ON CONFLICT"
                              " (store_id) DO UPDATE SET day_no = excluded.day_no, state = excluded.state,"
                              " saved_at = excluded.saved_at, rev = excluded.rev",
                              (self.store_id, self.day_no, state, now, rev))
                else:
                    c.execute("UPDATE days SET rev = ?, saved_at = ? WHERE store_id = ?", (rev, now, self.store_id))
                c.executemany("INSERT INTO activity (store_id, day_no, at, clock, agent, text, job_ids, by)"
                              " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                              [(self.store_id, self.day_no, now, e.time, e.agent, e.text, json.dumps(e.job_ids), e.by)
                               for e in reversed(new_log)])
                c.executemany("INSERT INTO notices (store_id, day_no, id, at, recipient, kind, title, handled_by, data)"
                              " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (store_id, day_no, id) DO UPDATE SET"
                              " handled_by = excluded.handled_by, data = excluded.data",
                              [(self.store_id, self.day_no, n.id, n.at, n.to, n.kind, n.title, n.handled_by, js)
                               for n, js in changed])
            self.rev = self.version = rev
            self._logged = len(self.log)
            self._notices_saved.update({n.id: js for n, js in changed})
            if len(self._notices_saved) > len(self.notices):  # forget the ones that have left the bell
                keep = {n.id for n in self.notices}
                self._notices_saved = {k: v for k, v in self._notices_saved.items() if k in keep}

    # ------------------------------------------------------------------ setup
    def load_sample(self) -> None:
        """The demo day, exactly as it first opens: automatic fixes are on again too."""
        self.autopilot = True
        techs = read_technicians((DATA_DIR / "technicians.csv").read_text())
        jobs, assigned = read_bookings((DATA_DIR / "bookings.csv").read_text(), {t.id for t in techs})
        self.load(techs, jobs, assigned, label="sample day", kind="sample")

    def load_empty(self, techs: list[Technician] | None = None) -> None:
        techs = techs or read_technicians((DATA_DIR / "technicians.csv").read_text())
        self.load(techs, [], {}, label="empty day", kind="empty")

    def load(self, techs: list[Technician], jobs: list[Job], assigned: dict[str, str], label: str,
             kind: str = "upload") -> None:
        with self.lock:
            if not techs:
                raise LaneError("Add at least one technician.")
            ids = [j.id for j in jobs]
            if len(ids) != len(set(ids)):
                raise LaneError("Two bookings share the same RO number.")
            plan = {t.id: [] for t in techs}
            world = World(clock=8.0, techs={t.id: t for t in techs}, jobs={j.id: j for j in jobs}, plan=plan,
                          learned=self.learned)
            for j in sorted(jobs, key=lambda j: j.appointment):
                tid = assigned.get(j.id) or self._default_tech(world, j)
                if tid is None:
                    raise LaneError(f"No technician can take the {j.car}: it needs an EV-certified technician.")
                plan[tid].append(j.id)
            for t in plan:
                plan[t].sort(key=lambda jid: world.jobs[jid].appointment)
            self.world = world
            self.baseline = world.copy()
            self.day_kind = kind
            # a new day: what the database already holds belongs to the previous one
            self.day_no += 1
            self._logged = 0
            self._notices_saved = {}
            self.log: list[LogEntry] = []
            self.decisions: dict[str, list[str]] = {}
            self.notified: set[str] = set()
            self.last_changes: list[dict] = []
            self._mark_plan()
            self.events: list[dict] = []
            # a new day: notifications about the old day's cars no longer apply
            self.notices = []
            self._reloaded = True
            c = self.learned.counts
            self._log("Forecast", f"Loaded the {label}: {len(jobs)} bookings across {len(techs)} bays. Learned from "
                      f"{c['repair_orders']:,} past repair orders, {c['parts_deliveries']:,} parts deliveries and "
                      f"{c['appointments']:,} bookings.")
            self.refresh(first=True)

    def _default_tech(self, world: World, job: Job) -> str | None:
        options = [t for t in world.techs.values()
                   if not (JOB_TYPES[job.type].get("needs_ev") and not t.ev_certified)]
        if not options:
            return None
        load = lambda t: sum(world.jobs[j].book_hours for j in world.plan[t.id])  # noqa: E731
        return min(options, key=load).id

    # ------------------------------------------------------------------ core loop
    def refresh(self, first: bool = False) -> None:
        self.fc = forecast(self.world)
        self.recs = recommend(self.world)
        if first:
            risky = sorted(((j, f["p_late"]) for j, f in self.fc["jobs"].items() if f["p_late"] >= RISK_WATCH),
                           key=lambda x: -x[1])
            if risky:
                top = ", ".join(f"{self.world.jobs[j].car} ({round(p * 100)}%)" for j, p in risky[:3])
                self._log("Forecast", f"Simulated the day 1,000 times. {len(risky)} pickups have a 25%+ chance of "
                          f"missing their promised time. Highest: {top}.", [j for j, _ in risky[:3]])
            else:
                self._log("Forecast", "Simulated the day 1,000 times. No pickup currently has a 25%+ chance of "
                          "running late.")
        else:
            self._customer_agent()

    def _log(self, agent: str, text: str, job_ids: list[str] | None = None) -> None:
        self.log.insert(0, LogEntry(time=self.world.clock, agent=agent, text=text, job_ids=job_ids or [], by=self.actor))

    def _behind(self) -> bool:
        row = self.db.one("SELECT rev FROM days WHERE store_id = ? FOR UPDATE" if self.db.shared and self.db.in_transaction
                          else "SELECT rev FROM days WHERE store_id = ?", (self.store_id,))
        return row is not None and row["rev"] != self.rev

    def catch_up(self) -> None:
        """Read the day again if another copy of the server has saved a newer one."""
        if not self.db or self.db.in_transaction or not self._behind():
            return
        with self.lock:
            if self._behind():  # a change made by this copy may have finished while waiting for the lock
                self._open_saved_day()

    @contextmanager
    def _unit(self):
        """One change to the day. Catch up with any newer save, make the change, save it. If anything fails,
        nothing is saved and the day is read again, so memory never holds half a change. Once saved, open
        screens are told.

        On a database several server copies share (Postgres), the whole change is one transaction that starts
        by locking this store's row, so no other copy changes the day at the same time."""
        with self.lock:
            if not self.db:
                yield
                return
            nested = self.db.in_transaction
            try:
                with self.db.transaction() if self.db.shared else nullcontext():
                    if self._behind():
                        self._open_saved_day()
                    yield
            except BaseException:
                if not nested:
                    self._open_saved_day()  # throw away whatever the failed change left in memory
                raise
            if not nested and self.on_saved:
                try:
                    self.on_saved(self.store_id, self.rev)
                except Exception:  # noqa: BLE001 - telling screens must never undo a saved change
                    log.exception("Could not announce the change to %s", self.store_id)

    @contextmanager
    def acting(self, name: str | None, uid: str | None = None, tech_id: str | None = None, role: str | None = None):
        """Wrap every change a person makes: `with lane.acting(user.name, user.id, user.tech_id, user.role): ...`

        Log entries and notifications record who made the change. When the change succeeds, technicians
        whose bay changed are told, the version moves on (so open screens refresh) and the day is saved."""
        with self._unit():
            prev = (self.actor, self.actor_id, self.actor_tech, self.actor_role)
            self.actor, self.actor_id, self.actor_tech, self.actor_role = name, uid, tech_id, role
            plan = {t: list(q) for t, q in self.world.plan.items()}
            jobs = set(self.world.jobs)
            self._told, self._reloaded = set(), False
            try:
                yield self
                if not self._reloaded:
                    self._queue_notices(plan, jobs)
                self.touch()
                self.save()
            finally:
                self.actor, self.actor_id, self.actor_tech, self.actor_role = prev

    def touch(self) -> None:
        self.version += 1

    # ------------------------------------------------------------------ notifications
    def _notify(self, to: str, kind: str, title: str, text: str = "", job_ids: list[str] | None = None,
                action: str | None = None, data: dict | None = None, by_foresight: bool = False) -> Notice:
        """`by_foresight`: Foresight's own re-planning, which the person whose action set it off should hear about too."""
        self.notice_seq += 1
        n = Notice(id=self.notice_seq, at=time.time(), clock=self.world.clock, to=to, kind=kind, title=title,
                   text=text, job_ids=job_ids or [], by="Foresight" if by_foresight else self.actor,
                   by_id=None if by_foresight else self.actor_id, by_tech=None if by_foresight else self.actor_tech,
                   action=action, data=data or {})
        self.notices.append(n)
        if len(self.notices) > MAX_NOTICES:
            self.notices = self.notices[-MAX_NOTICES:]
        if to.startswith("tech:"):
            for j in n.job_ids:
                self._told.add((to[5:], j))
        return n

    @staticmethod
    def _sees(n: Notice, uid: str, can_plan: bool, tech_id: str | None) -> bool:
        if n.by_id is not None and n.by_id == uid:
            return False  # nobody is notified about their own change
        return (n.to == MANAGERS and can_plan) or (tech_id is not None and n.to == f"tech:{tech_id}")

    def notices_for(self, uid: str, can_plan: bool, tech_id: str | None, limit: int = 100) -> dict:
        with self.lock:
            mine = [n for n in self.notices if self._sees(n, uid, can_plan, tech_id)]
            items = []
            for n in reversed(mine[-limit:]):
                d = n.model_dump(exclude={"read_by", "by_id"})
                d["read"] = uid in n.read_by
                items.append(d)
            return {"items": items, "unread": sum(1 for n in mine if uid not in n.read_by)}

    def told(self, tech_id: str, job_id: str) -> bool:
        """Whether this technician has been notified about this car, for example when it moved to another bay."""
        with self.lock:
            return any(n.to == f"tech:{tech_id}" and job_id in n.job_ids for n in self.notices)

    def unread_count(self, uid: str, can_plan: bool, tech_id: str | None) -> int:
        with self.lock:
            return sum(1 for n in self.notices if self._sees(n, uid, can_plan, tech_id) and uid not in n.read_by)

    def mark_read(self, uid: str, can_plan: bool, tech_id: str | None, ids: list[int] | None) -> None:
        with self._unit():
            want = None if ids is None else set(ids)
            for n in self.notices:
                if (want is None or n.id in want) and self._sees(n, uid, can_plan, tech_id) and uid not in n.read_by:
                    n.read_by.append(uid)
            self.save(day=False)

    def handle_notice(self, nid: int, resolution: str) -> None:
        """A manager answers a notification: the customer approved or declined extra work, or it has been dealt with."""
        with self.lock:
            n = next((x for x in self.notices if x.id == nid and x.to == MANAGERS), None)
            if n is None:
                raise LaneError("That notification is no longer here.")
            if n.handled_by:
                when = n.data.get("clock_handled")
                raise LaneError(f"{n.handled_by} already dealt with this" + (f" at {fmt(when)}." if when is not None else "."))
            first = (self.actor or "The service manager").split(" ")[0]
            job = self.world.jobs.get(n.job_ids[0]) if n.job_ids else None
            if n.action == "approve_extra" and resolution == "approved":
                if job is None or job.status in ("done", "cancelled", "no_show"):
                    raise LaneError("That car is no longer being worked on, so the extra work can't be added. "
                                    "Mark it as dealt with instead.")
                self.event(EventIn(kind="job_overrun", job_id=job.id, extra_hours=n.data.get("extra_hours", 0.5)), announce=False)
                reply = (f"{first}: the customer said yes to the extra work on the {job.car}",
                         f"About {round(n.data.get('extra_hours', 0.5) * 60)} minutes added to the plan.")
            elif n.action == "approve_extra" and resolution == "declined":
                if job:
                    self._log("Manager", f"{job.customer} said no to the extra work on the {job.car}.", [job.id])
                reply = (f"{first}: the customer said no to the extra work" + (f" on the {job.car}" if job else ""),
                         "Finish the original job only.")
            else:
                reply = (f"{first} has seen your " + ("message" if n.kind == "message" else "report")
                         + (f" about the {job.car}" if job else ""), "")
            n.handled_by, n.handled_at, n.resolution = self.actor, time.time(), resolution
            n.data["clock_handled"] = self.world.clock
            if self.actor_id and self.actor_id not in n.read_by:
                n.read_by.append(self.actor_id)
            if n.by_tech:
                self._notify(f"tech:{n.by_tech}", "answer", reply[0], reply[1], n.job_ids)

    def _queue_notices(self, before: dict[str, list[str]], jobs_before: set[str]) -> None:
        """Tell each technician when someone else adds cars to their bay, takes cars away or changes their next car."""
        after = self.world.plan
        where = {j: t for t, q in before.items() for j in q}
        now = {j: t for t, q in after.items() for j in q}
        who = (self.actor or "Foresight").split(" ")[0]
        for t, q in after.items():
            if t not in self.world.techs:
                continue
            # a technician's own bay: only cars Foresight moved in or out as a result count, not their own re-ordering
            own = t == self.actor_tech
            old = before.get(t, [])
            lines, ids = [], []
            for j in q:
                if j in old or (t, j) in self._told:
                    continue
                job = self.world.jobs[j]
                if j not in jobs_before:
                    lines.append(f"New: {'an urgent ' if job.urgent else 'a '}walk-in, the {job.car}, promised by "
                                 f"{fmt(job.promised)}.")
                elif where.get(j) in self.world.techs:
                    lines.append(f"The {job.car} moved to your bay from {self.world.techs[where[j]].bay}.")
                else:
                    lines.append(f"The {job.car} was added to your bay.")
                ids.append(j)
            for j in old:
                if j in q or (t, j) in self._told or j not in self.world.jobs:
                    continue
                job = self.world.jobs[j]
                if now.get(j) in self.world.techs:
                    lines.append(f"The {job.car} moved to {self.world.techs[now[j]].bay} "
                                 f"({self.world.techs[now[j]].name}).")
                else:
                    lines.append(f"The {job.car} is no longer on your list.")
                ids.append(j)
            nxt = lambda qq: next((j for j in qq if j in self.world.jobs and self.world.jobs[j].status == "scheduled"), None)  # noqa: E731
            if not own and not lines and old and nxt(old) != nxt(q) and nxt(q) is not None and (t, nxt(q)) not in self._told:
                lines.append(f"Your next car is now the {self.world.jobs[nxt(q)].car}.")
                ids.append(nxt(q))
            if lines and own:
                self._notify(f"tech:{t}", "queue", "Foresight re-planned your bay", " ".join(lines), ids, by_foresight=True)
            elif lines:
                self._notify(f"tech:{t}", "queue", f"{who} changed your bay" if self.actor else "Your bay changed",
                             " ".join(lines), ids)

    def _note(self, job_id: str, text: str) -> None:
        self.decisions.setdefault(job_id, []).append(f"{fmt(self.world.clock)}: {text}")

    def _customer_agent(self) -> None:
        for jid, f in self.fc["jobs"].items():
            job = self.world.jobs[jid]
            if f["p_late"] < RISK_NOTIFY or jid in self.notified or job.status == "done":
                continue
            self.notified.add(jid)
            if job.urgent:
                tech = self.world.techs[f["tech"]]
                why = f"{tech.name}, our EV-certified technician, has to finish the job already on the lift" if job.type == "ev" \
                    else "the bay that can take it has to finish the job already on the lift"
            elif job.part and job.part.source == "sister":
                why = f"a part is coming from our {SISTER_STORE}"
            elif any("urgent" in d.lower() for d in self.decisions.get(jid, [])):
                why = "we have fitted in an urgent repair ahead of it"
            elif job.part:
                why = f"we are waiting on the {job.part.name}"
            else:
                why = "the workshop is running behind"
            eta = "tomorrow morning" if f["p80"] >= 24 else f"around {fmt(ceil_quarter(f['p80']))}"
            self._log("Customer", f'Texted {job.customer}: "Your {job.car} is now expected {eta} instead of '
                      f'{fmt(job.promised)}, because {why}. We will message you when it is ready."', [jid])
            self._note(jid, f"customer warned early, new estimate {eta}")
            self._notify(MANAGERS, "risk", f"The {job.car} is likely to be late",
                         f"{round(f['p_late'] * 100)}% chance of missing the {fmt(job.promised)} promise. Foresight "
                         f"texted {job.customer} a new estimate: {eta}.", [jid])

    # ------------------------------------------------------------------ dispatch
    def _reason(self, change: dict, before: World, after: World) -> str:
        a = change["action"]
        job = after.jobs[a["job_id"]]
        if a["kind"] == "transfer":
            return f"Requested the {job.part.name} for the {job.car} from the {SISTER_STORE}. " + \
                self._transfer_why(before.jobs[job.id].part, job.part.eta)
        t_from, t_to = before.techs[a["from_tech"]], after.techs[a["to_tech"]]
        b = simulate_bay(before, a["from_tech"], 1, 0, median=True).start.get(a["job_id"])
        c = simulate_bay(after, a["to_tech"], 1, 0, median=True).start.get(a["job_id"])
        parts = []
        if a["from_tech"] == a["to_tech"]:
            parts.append(f"Re-sequenced {t_to.bay} so the {job.car} starts around {fmt(float(c[0]))}")
        else:
            parts.append(f"Moved the {job.car} ({JOB_TYPES[job.type]['label']}) from {t_from.name} to {t_to.name}")
            if t_from.ev_certified and any(before.jobs[x].urgent for x in before.plan[a["from_tech"]]):
                parts.append(f"{t_from.name}'s bay is needed for the urgent EV, and {t_from.name} is EV-certified")
            sf, st = self.learned.tech_type(t_from.id, job.type), self.learned.tech_type(t_to.id, job.type)
            if sf and st and sf["mean"] - st["mean"] > 0.12:
                parts.append(f"{t_to.name} averages {st['mean']:.2f}× book time on {type_noun(job.type)} jobs, "
                             f"against {sf['mean']:.2f}× for {t_from.name}")
        if b is not None and c is not None and float(c[0]) < float(b[0]) - 0.2:
            parts.append(f"it can now start around {fmt(float(c[0]))} instead of {fmt(float(b[0]))}")
        rb, ra = change.get("risk_before"), change.get("risk_after")
        if len(parts) == 1 and rb is not None and rb - ra > 0.05:
            parts.append(f"its chance of running late falls from {round(rb * 100)}% to {round(ra * 100)}%")
        elif len(parts) == 1 and a["from_tech"] != a["to_tech"]:
            parts.append(f"this frees time in {t_from.bay} so the jobs around it finish on time")
        text = ". ".join(p[0].upper() + p[1:] for p in parts) + "."
        if change["late_reduction"] > 0.05:
            text += f" Expected late pickups fall by {change['late_reduction']:.1f}."
        return text

    def _transfer_why(self, vendor_part, sister_eta: float) -> str:
        s = self.learned.supplier(vendor_part.vendor)
        late = round((1 - s["on_time"]) * 100)
        if sister_eta + 0.25 < vendor_part.eta:
            return (f"It should arrive by about {fmt(sister_eta + 0.25)}, earlier than {vendor_part.vendor}'s "
                    f"{fmt(vendor_part.eta)} delivery.")
        return (f"{vendor_part.vendor} is more than 30 minutes late {late}% of the time; the transfer should "
                f"arrive by about {fmt(sister_eta + 0.25)}.")

    def _record_changes(self, start: World, changes: list[dict]) -> None:
        w = start
        for ch in changes:
            nxt = apply(w, Action.from_dict(ch["action"]))
            text = self._reason(ch, w, nxt)
            self._log("Parts" if ch["action"]["kind"] == "transfer" else "Dispatch", text, [ch["action"]["job_id"]])
            self._note(ch["action"]["job_id"], text)
            w = nxt

    def run_dispatch(self, reason: str, full: bool = True) -> None:
        before = self.world
        if full:
            new, changes, info = full_replan(before)
        else:
            new, changes = local_search(before)
            info = {"cp_sat_used": False}
        moved = []
        if info.get("cp_sat_used"):
            moved = [j for j in new.jobs if new.tech_of(j) != before.tech_of(j)]
            # report the net effect: each job that ends up in a different bay, plus part transfers
            moved = [j for t, q in new.plan.items() for j in q if before.tech_of(j) != t]
            risk_b, risk_a = objective(before)["late_by"], objective(new)["late_by"]
            self._log("Dispatch", f"{reason}: rebuilt the day's plan with the optimiser (skills, EV certification, "
                      f"shifts, arrival and parts-ready times), then refined it in simulation: risk score "
                      f"{info['current_score']:.2f} → {objective(new)['score']:.2f} (lower is better)."
                      + (f" {len(moved)} jobs change bays." if moved else ""), moved)
            for j in moved:
                ch = {"action": {"kind": "move", "job_id": j, "from_tech": before.tech_of(j), "to_tech": new.tech_of(j),
                                 "position": None}, "late_reduction": 0,
                      "risk_before": risk_b.get(j, 0.0), "risk_after": risk_a.get(j, 0.0)}
                text = self._reason(ch, before, new)
                self._log("Dispatch", text, [j])
                self._note(j, text)
            for ch in changes:
                if ch["action"]["kind"] == "transfer":
                    text = self._reason(ch, before, new)
                    self._log("Parts", text, [ch["action"]["job_id"]])
                    self._note(ch["action"]["job_id"], text)
            for j, job in new.jobs.items():
                bp = before.jobs[j].part if j in before.jobs else None
                if job.part and bp and job.part.source == "sister" and bp.source == "vendor" and \
                        not any(c["action"]["job_id"] == j and c["action"]["kind"] == "transfer" for c in changes):
                    text = self._reason({"action": {"kind": "transfer", "job_id": j}, "late_reduction": 0}, before, new)
                    self._log("Parts", text, [j])
                    self._note(j, text)
        elif changes:
            self._record_changes(before, changes)
        elif full:
            self._log("Dispatch", f"{reason}: Foresight checked every possible change to the schedule and parts. "
                      "The current plan is already the best one.")
        self.world = new
        self.last_changes = changes
        if new.plan != before.plan:
            self._mark_plan()

    def replan(self) -> None:
        with self.lock:
            self.run_dispatch("You asked for a better plan")
            self.refresh()

    def apply_recommendation(self, index: int) -> None:
        with self.lock:
            if not 0 <= index < len(self.recs):
                raise LaneError("That recommendation is no longer available. The list has been refreshed.")
            ch = self.recs[index]
            before = self.world
            self.world = apply(before, Action.from_dict(ch["action"]))
            text = self._reason(ch, before, self.world)
            self._log("Parts" if ch["action"]["kind"] == "transfer" else "Dispatch", "Manager approved: " + text,
                      [ch["action"]["job_id"]])
            self._note(ch["action"]["job_id"], text)
            self.last_changes = [ch]
            if self.world.plan != before.plan:
                self._mark_plan()
            self.refresh()

    def move_job(self, job_id: str, tech_id: str, position: int | None = None) -> None:
        """A manager moves a car to another bay (or re-orders a bay) by hand. Without a `position` it goes where it
        does the day the least harm."""
        from .engine.optimise import best_slot, eligible
        with self.lock:
            job = self._job(self.world, job_id)
            if tech_id not in self.world.techs:
                raise LaneError("Choose a technician.")
            if self.world.locked(job_id):
                raise LaneError(f"The {job.car} is already being worked on and stays in its bay.")
            if not eligible(self.world, job_id, tech_id):
                raise LaneError(f"The {job.car} needs an EV-certified technician.")
            frm = self.world.tech_of(job_id)
            q = [x for x in self.world.plan[tech_id] if x != job_id]
            n_locked = sum(1 for x in q if self.world.locked(x))
            pos = (best_slot(self.world, job_id, tech_id) if position is None
                   else max(n_locked, min(position, len(q))))
            before = self.world
            self.world = apply(before, Action("move", job_id, frm, tech_id, pos))
            t_from, t_to = before.techs[frm], self.world.techs[tech_id]
            what = (f"Moved the {job.car} from {t_from.name} to {t_to.name}" if frm != tech_id
                    else f"Re-ordered {t_to.bay} so the {job.car} is number {pos + 1} in the queue")
            self._log("Manager", what + ".", [job_id])
            self._note(job_id, what)
            if job_id not in self.hand_moves:
                self.hand_moves.append(job_id)
            self.refresh()

    # ------------------------------------------------------------------ undoing moves made by hand
    def _mark_plan(self) -> None:
        """Remember the plan as Foresight set it. Moves made by hand after this can be undone."""
        self.foresight_plan = {t: list(q) for t, q in self.world.plan.items()}
        self.hand_moves = []

    def _restored_plan(self, world: World) -> dict[str, list[str]]:
        """Today's plan with every car that hasn't started put back where Foresight had it.
        Cars already being worked on stay in their bay; new bookings, and cars whose old bay
        can no longer take them, stay where they are now."""
        from .engine.optimise import eligible
        out = {t: [j for j in q if world.locked(j)] for t, q in world.plan.items()}
        placed = {j for q in out.values() for j in q}
        on_plan = {j for q in world.plan.values() for j in q}
        for t, q in self.foresight_plan.items():
            if t not in out:
                continue
            for j in q:
                if j in on_plan and j not in placed and eligible(world, j, t):
                    out[t].append(j)
                    placed.add(j)
        for t, q in world.plan.items():
            out[t].extend(j for j in q if j not in placed)
        return out

    def _hand_moved(self) -> list[str]:
        """Cars moved by hand that are no longer where Foresight planned them."""
        w = self.world
        moved = [j for j in self.hand_moves if j in w.jobs and not w.locked(j)]
        if not moved:
            return []
        restored = self._restored_plan(w)
        where = lambda plan: {j: (t, i) for t, q in plan.items() for i, j in enumerate(q)}  # noqa: E731
        now, then = where(w.plan), where(restored)
        return [j for j in moved if now.get(j) != then.get(j)]

    def undo_hand_moves(self) -> None:
        """Put every car moved by hand back where Foresight last planned it."""
        with self.lock:
            cars = self._hand_moved()
            if not cars:
                raise LaneError("There are no moves made by hand to undo.")
            w = self.world.copy()
            w.plan = self._restored_plan(self.world)
            self.world = w
            names = ", ".join(w.jobs[j].car for j in cars)
            what = (f"Undid {len(cars)} moves made by hand ({names}) and put those cars back"
                    if len(cars) > 1 else f"Undid the move made by hand and put the {names} back")
            self._log("Manager", what + " where Foresight had planned them.", cars)
            for j in cars:
                self._note(j, "Moved back to where Foresight had planned it")
            self.hand_moves = []
            self.refresh()

    # ------------------------------------------------------------------ time and disruptions
    @staticmethod
    def _advance(world: World, to: float) -> None:
        for t in world.plan:
            med = simulate_bay(world, t, 1, 0, median=True)
            for jid in world.plan[t]:
                job = world.jobs[jid]
                if job.status in ("done",):
                    continue
                s, e = float(med.start[jid][0]), float(med.end[jid][0])
                if job.status == "scheduled" and s < to:
                    job.status, job.fixed_start, job.arrived = "in_progress", s, True
                if job.status == "in_progress" and e <= to:
                    job.status, job.actual_end = "done", e
        for job in world.jobs.values():
            if job.appointment <= to and job.status == "scheduled":
                job.arrived = True
        world.clock = to

    def advance_clock(self, to: float) -> None:
        with self.lock:
            if to <= self.world.clock:
                raise LaneError(f"The workshop clock can only move forward from {fmt(self.world.clock)}.")
            if to > 19:
                raise LaneError("The workshop clock cannot go past 7:00 PM.")
            self.world, self.baseline = self.world.copy(), self.baseline.copy()
            self._advance(self.world, to)
            self._advance(self.baseline, to)
            self._log("Event", f"Workshop time moved to {fmt(to)}. Cars already being worked on stay where they are.")
            if self.autopilot:
                self.run_dispatch("Routine check", full=False)
            self.refresh()

    def _job(self, world: World, job_id: str | None) -> Job:
        if not job_id or job_id not in world.jobs or world.tech_of(job_id) is None:
            raise LaneError("Choose a job that is on today's schedule.")
        return world.jobs[job_id]

    def event(self, e: EventIn, announce: bool = True) -> None:
        with self.lock:
            w, b = self.world.copy(), self.baseline.copy()
            owner = w.tech_of(e.job_id) if e.job_id and e.job_id in w.jobs else None
            job: Job | None = None
            replan = True
            if e.kind == "part_delay":
                job = self._job(w, e.job_id)
                if job.part is None:
                    raise LaneError(f"The {job.car} is not waiting on a part.")
                if e.new_eta is None or e.new_eta <= w.clock:
                    raise LaneError("Give the new delivery time, later than the current workshop time.")
                self.events.append(e.model_dump())
                self.world, self.baseline = w, b
                self._log("Event", f"{job.part.vendor} says the {job.car}'s {job.part.name} will now arrive at "
                          f"{fmt(e.new_eta)}.", [job.id])
                if job.part.source == "sister":
                    self._log("Parts", f"No action needed. The {job.part.name} are already coming from the "
                              f"{SISTER_STORE}, due about {fmt(job.part.eta + 0.25)}.", [job.id])
                else:
                    job.part.eta, job.part.confirmed = e.new_eta, True
                bp = b.jobs[job.id].part
                if bp and bp.source == "vendor":
                    bp.eta, bp.confirmed = e.new_eta, True
                label = "Part delay"
            elif e.kind == "part_arrived":
                job = self._job(w, e.job_id)
                if job.part is None:
                    raise LaneError(f"The {job.car} is not waiting on a part.")
                if job.status == "done":
                    raise LaneError(f"The {job.car} is already finished.")
                if job.status == "in_progress" and job.part.eta <= (job.fixed_start or 0):
                    raise LaneError(f"The {job.car}'s {job.part.name} were already here when work started.")
                for world in (w, b):
                    p = world.jobs[job.id].part
                    if p is not None:
                        p.eta, p.confirmed = world.clock, True
                self.world, self.baseline = w, b
                self._log("Event", f"The {job.car}'s {job.part.name} have arrived.", [job.id])
                label = "Part arrival"
            elif e.kind == "part_needed":
                job = self._job(w, e.job_id)
                if job.status == "done":
                    raise LaneError(f"The {job.car} is already finished.")
                name = (e.part_name or "").strip()
                if not name:
                    raise LaneError("Say which part is needed.")
                if e.new_eta is None or e.new_eta <= w.clock:
                    raise LaneError("Give the time the part is due, later than the current workshop time.")
                vendor = (e.part_vendor or "").strip() or "Supplier not known yet"
                for world in (w, b):
                    wj = world.jobs[job.id]
                    old = wj.part
                    if old is not None and old.eta > world.clock and not (wj.status == "in_progress"
                                                                          and old.eta <= (wj.fixed_start or 0)):
                        # still waiting for the first part: the car is ready when the later of the two is here
                        later = e.new_eta >= old.eta
                        wj.part = Part(name=f"{old.name} and {name}", vendor=vendor if later else old.vendor,
                                       eta=max(old.eta, e.new_eta), source="vendor" if later else old.source,
                                       confirmed=False if later else old.confirmed)
                    else:
                        wj.part = Part(name=name, vendor=vendor, eta=e.new_eta)
                self.world, self.baseline = w, b
                job = w.jobs[job.id]
                where = "The car waits on the lift" if job.status == "in_progress" else "The car can't start"
                self._log("Event", f"The {job.car} needs another part: {name} from {vendor}, due {fmt(e.new_eta)}. "
                          f"{where} until it arrives.", [job.id])
                self._note(job.id, f"needs {name}, due {fmt(e.new_eta)}")
                label = "Part needed"
            elif e.kind in ("cancellation", "no_show"):
                job = self._job(w, e.job_id)
                if w.locked(job.id):
                    raise LaneError(f"The {job.car} is already being worked on.")
                for world in (w, b):
                    t = world.tech_of(job.id)
                    if t:
                        world.plan[t].remove(job.id)
                    world.jobs[job.id].status = "cancelled" if e.kind == "cancellation" else "no_show"
                self.world, self.baseline = w, b
                what = "cancelled" if e.kind == "cancellation" else "did not show up for"
                self._log("Event", f"{job.customer} {what} the {fmt(job.appointment)} {job.car} "
                          f"{type_noun(job.type)} booking.", [job.id])
                label = "Cancellation" if e.kind == "cancellation" else "No-show"
            elif e.kind == "walk_in":
                n = e.walk_in
                if n is None:
                    raise LaneError("Describe the walk-in car.")
                job = self._make_job(n, appointment=w.clock, arrived=True)
                if job.promised <= w.clock:
                    raise LaneError("The promised time must be later than the current workshop time.")
                for world in (w, b):
                    world.jobs[job.id] = job.model_copy(deep=True)
                    tid = self._naive_slot(world, job)
                    if tid is None:
                        raise LaneError("No technician on shift can take this job.")
                    q = world.plan[tid]
                    first_open = next((i for i, x in enumerate(q) if not world.locked(x)), len(q))
                    q.insert(first_open, job.id)
                self.world, self.baseline = w, b
                urgent = "Urgent walk-in" if job.urgent else "Walk-in"
                needs = " Needs an EV-certified technician." if JOB_TYPES[job.type].get("needs_ev") else ""
                self._log("Event", f"{urgent}: {job.customer}'s {job.car} for {type_noun(job.type)} work, promised "
                          f"by {fmt(job.promised)}.{needs}", [job.id])
                self._note(job.id, f"{urgent.lower()} placed in {w.techs[w.tech_of(job.id)].bay}")
                label = urgent
            elif e.kind == "tech_leaves":
                if e.tech_id not in w.techs:
                    raise LaneError("Choose a technician.")
                at = e.at if e.at is not None else w.clock
                if at < w.clock:
                    raise LaneError("The leaving time cannot be earlier than the current workshop time.")
                for world in (w, b):
                    world.techs[e.tech_id].shift_end = at
                self.world, self.baseline = w, b
                self._log("Event", f"{w.techs[e.tech_id].name} has to leave at {fmt(at)}.")
                label = "Technician leaving"
            elif e.kind == "job_overrun":
                job = self._job(w, e.job_id)
                if job.status == "done":
                    raise LaneError(f"The {job.car} is already finished.")
                extra = e.extra_hours or 0
                if extra <= 0:
                    raise LaneError("Give the extra hours the job needs.")
                for world in (w, b):
                    world.jobs[job.id].extra_hours += extra
                self.world, self.baseline = w, b
                self._log("Event", f"The technician found more work on the {job.car}: about "
                          f"{round(extra * 60)} extra minutes.", [job.id])
                label = "Job overrun"
            elif e.kind == "extra_work":
                job = self._job(w, e.job_id)
                if self.actor_role in ("manager", "admin"):
                    raise LaneError("Once the customer agrees, add the time with 'A job needs more time'.")
                if job.status == "done":
                    raise LaneError(f"The {job.car} is already finished.")
                if not e.extra_hours or e.extra_hours <= 0:
                    raise LaneError("Say roughly how long the extra work would take.")
                what = (e.note or "").strip()
                if not what:
                    raise LaneError("Say what extra work you found.")
                self._log("Event", f"Extra work found on the {job.car}: {what}, about {round(e.extra_hours * 60)} "
                          f"minutes. Waiting for {job.customer} to say yes or no.", [job.id])
                replan = False
                label = "Extra work found"
            elif e.kind == "job_start":
                job = self._job(w, e.job_id)
                if job.status != "scheduled":
                    raise LaneError(f"The {job.car} is already {'finished' if job.status == 'done' else 'being worked on'}.")
                tid = w.tech_of(job.id)
                busy = next((x for x in w.plan[tid] if w.jobs[x].status == "in_progress"), None)
                if busy:
                    raise LaneError(f"Mark the {w.jobs[busy].car} as finished first: it's still in {w.techs[tid].bay}.")
                if job.part is not None and job.part.eta > w.clock:
                    raise LaneError(f"The {job.car} is waiting for its {job.part.name} (due {fmt(job.part.eta)}). "
                                    "Report the part as arrived first.")
                for world in (w, b):
                    wj = world.jobs[job.id]
                    t = world.tech_of(job.id)
                    if wj.status != "scheduled" or t != tid or any(world.jobs[x].status == "in_progress" for x in world.plan[t]):
                        continue  # without Foresight the car may be somewhere else; leave that copy of the day alone
                    wj.status, wj.fixed_start, wj.arrived = "in_progress", world.clock, True
                    q = world.plan[t]
                    q.remove(job.id)
                    q.insert(next((i for i, x in enumerate(q) if not world.locked(x)), len(q)), job.id)
                self.world, self.baseline = w, b
                self._log("Event", f"Work started on the {job.car} in {w.techs[tid].bay}.", [job.id])
                label = "Car started"
            elif e.kind == "job_done":
                job = self._job(w, e.job_id)
                if job.status != "in_progress":
                    raise LaneError(f"The {job.car} is {'already finished' if job.status == 'done' else 'not being worked on yet'}.")
                for world in (w, b):
                    wj = world.jobs[job.id]
                    if wj.status == "in_progress":
                        wj.status, wj.actual_end = "done", max(world.clock, wj.fixed_start or world.clock)
                        if wj.part is not None and wj.part.eta > world.clock:
                            wj.part.eta, wj.part.confirmed = world.clock, True
                self.world, self.baseline = w, b
                late = w.clock > job.promised + 0.05
                self._log("Event", f"The {job.car} is finished and ready for {job.customer}"
                          + (f", {round((w.clock - job.promised) * 60)} minutes after the promised time." if late else
                             f", before the promised {fmt(job.promised)}."), [job.id])
                label = "Car finished"
            elif e.kind == "message":
                text = (e.note or "").strip()
                if not text:
                    raise LaneError("Write a message.")
                if e.job_id:
                    job = self._job(w, e.job_id)
                if self.actor_role not in ("technician", None) and not e.tech_id and not owner:
                    raise LaneError("Choose who the message is for.")
                replan = False
                label = "Message"
            else:  # pragma: no cover - validated by the model
                raise LaneError("Unknown event.")
            if e.kind not in NOTE_KINDS and e.kind not in ("part_delay", "job_start", "job_done"):
                self.events.append(e.model_dump())
            before = {j: f["p_late"] for j, f in self.fc["jobs"].items()}
            if replan:
                if self.autopilot:
                    # starting or finishing a car is routine: a quick local search keeps the technician waiting less
                    self.run_dispatch(label, full=e.kind not in ("job_start", "job_done", "part_arrived"))
                self.refresh()
            if announce:
                self._announce(e, self.world.jobs.get(job.id) if job else None, owner, before)

    def _announce(self, e: EventIn, job: Job | None, owner: str | None, before: dict[str, float]) -> None:
        """Tell the people who need to know: managers about anything a technician reports, and a technician
        about changes someone else made to the cars in their bay."""
        first = (self.actor or "Someone").split(" ")[0]
        car = f"the {job.car}" if job else ""
        ids = [job.id] if job else []
        mins = round((e.extra_hours or 0) * 60)
        risk = ""
        if job is not None and job.id in self.fc["jobs"] and job.status != "done":
            p, was = self.fc["jobs"][job.id]["p_late"], before.get(job.id)
            risk = (f" Chance of missing the {fmt(job.promised)} promise: {round(p * 100)}%"
                    + (f", was {round(was * 100)}%." if was is not None and round(was * 100) != round(p * 100) else "."))
        part = job.part.name if job and job.part else "part"
        vendor = (e.part_vendor or "").strip() or "a supplier not chosen yet"
        if self.actor_role == "technician":
            action, data = None, {}
            if e.kind == "job_overrun":
                title, text = f"{first}: {car} needs more time", f"About {mins} extra minutes.{risk}"
            elif e.kind == "part_delay":
                title, text = f"{first}: a part for {car} is late", f"The {part} now arrive at {fmt(e.new_eta)}.{risk}"
            elif e.kind == "part_arrived":
                title, text = f"{first}: {car}'s part arrived", f"The car can be worked on now.{risk}"
            elif e.kind == "part_needed":
                title = f"{first}: {car} needs another part"
                text = f"{e.part_name} from {vendor}, due {fmt(e.new_eta)}. Check it has been ordered.{risk}"
                action = "acknowledge"
            elif e.kind == "extra_work":
                note = (e.note or "").strip().rstrip(".")
                title = f"{first} found extra work on {car}"
                text = f"{note}. About {mins} minutes. Ask {job.customer} whether they want it done."
                action, data = "approve_extra", {"extra_hours": e.extra_hours, "note": note}
            elif e.kind == "job_start":
                title, text = f"{first} started {car}", f"Promised by {fmt(job.promised)}.{risk}"
            elif e.kind == "job_done":
                late = self.world.clock > job.promised + 0.05
                title = f"{first} finished {car}"
                text = (f"Ready for {job.customer}, {round((self.world.clock - job.promised) * 60)} minutes after the "
                        f"promised {fmt(job.promised)}." if late else f"Ready for {job.customer}, on time.")
            elif e.kind == "tech_leaves":
                title = f"{first} has to leave at {fmt(self.world.techs[e.tech_id].shift_end)}"
                text = ("Foresight has re-planned the cars in their bay." if self.autopilot
                        else "Their cars need a new plan: open Optimise.")
                action = "acknowledge"
            elif e.kind == "message":
                title, text, action = f"Message from {first}" + (f" about {car}" if job else ""), (e.note or "").strip(), "acknowledge"
            else:
                return
            self._notify(MANAGERS, e.kind, title, text, ids, action, data)
            return
        # a manager (or Foresight itself) changed something: tell the technician it affects
        tgt = e.tech_id if e.kind in ("tech_leaves", "message") and e.tech_id else owner
        if tgt is None or tgt == self.actor_tech or tgt not in self.world.techs:
            return
        if e.kind == "part_delay":
            title, text = f"{first}: a part for {car} is late", f"The {part} now arrive at {fmt(e.new_eta)}."
        elif e.kind == "part_arrived":
            title, text = f"{first}: {car}'s part arrived", "You can work on it now."
        elif e.kind == "part_needed":
            title, text = f"{first}: {car} needs another part", f"{e.part_name}, due {fmt(e.new_eta)}."
        elif e.kind == "job_overrun":
            title, text = f"{first} added time to {car}", f"About {mins} extra minutes."
        elif e.kind in ("cancellation", "no_show"):
            title = f"{job.customer} {'cancelled' if e.kind == 'cancellation' else 'did not come'}"
            text = f"{car[0].upper() + car[1:]} is off your list."
        elif e.kind == "tech_leaves":
            title, text = f"{first} changed your shift", f"Your shift now ends at {fmt(self.world.techs[tgt].shift_end)}."
        elif e.kind == "job_start":
            title, text = f"{first} marked {car} as started", ""
        elif e.kind == "job_done":
            title, text = f"{first} marked {car} as finished", ""
        elif e.kind == "message":
            title, text = f"Message from {first}" + (f" about {car}" if job else ""), (e.note or "").strip()
        else:
            return
        self._notify(f"tech:{tgt}", e.kind, title, text, ids)

    def _naive_slot(self, world: World, job: Job) -> str | None:
        """Where a busy manager would squeeze a walk-in: the first eligible bay."""
        for t in world.techs.values():
            if JOB_TYPES[job.type].get("needs_ev") and not t.ev_certified:
                continue
            if t.shift_end > world.clock:
                return t.id
        return None

    # ------------------------------------------------------------------ bookings and technicians
    def _make_job(self, n: NewJob, appointment: float | None = None, arrived: bool = False) -> Job:
        if n.type not in JOB_TYPES:
            raise LaneError(f"Job type must be one of: {', '.join(JOB_TYPES)}.")
        if not n.car.strip() or not n.customer.strip():
            raise LaneError("Give the car and the customer's name.")
        appt = n.appointment if appointment is None else appointment
        if n.promised <= appt:
            raise LaneError("The promised time must be after the appointment.")
        part = None
        if n.part_name:
            if n.part_eta is None:
                raise LaneError("Give the time the part is due.")
            part = Part(name=n.part_name, vendor=n.part_vendor or "Unknown supplier", eta=n.part_eta,
                        sister_available=n.part_sister_available)
        existing = set(self.world.jobs)
        k = 60001 + len(existing)
        while slug(f"RO-{k}") in existing:
            k += 1
        ro = f"RO-{k}"
        return Job(id=slug(ro), ro_number=ro, car=n.car.strip(), customer=n.customer.strip(), type=n.type,
                   book_hours=JOB_TYPES[n.type]["book_hours"], appointment=appt, promised=n.promised, part=part,
                   urgent=n.urgent, arrived=arrived)

    def add_booking(self, n: NewJob) -> None:
        with self.lock:
            job = self._make_job(n)
            tid = self._default_tech(self.world, job)
            if tid is None:
                raise LaneError("No technician can take this job: it needs an EV-certified technician.")
            for world in (self.world, self.baseline):
                world.jobs[job.id] = job.model_copy(deep=True)
                world.plan[tid].append(job.id)
                world.plan[tid].sort(key=lambda j: (world.locked(j) is False, world.jobs[j].appointment))
            self.world, self.baseline = self.world.copy(), self.baseline.copy()
            self._log("Manager", f"Added a booking: {job.customer}'s {job.car}, {type_noun(job.type)}, "
                      f"{fmt(job.appointment)} to {fmt(job.promised)}.", [job.id])
            self.refresh()

    def remove_booking(self, job_id: str) -> None:
        with self.lock:
            job = self._job(self.world, job_id)
            if self.world.locked(job_id):
                raise LaneError(f"The {job.car} has already started and cannot be removed.")
            for world in (self.world, self.baseline):
                t = world.tech_of(job_id)
                if t:
                    world.plan[t].remove(job_id)
                world.jobs.pop(job_id, None)
            self.world, self.baseline = self.world.copy(), self.baseline.copy()
            self._log("Manager", f"Removed the {job.car} booking.")
            self.refresh()

    def update_technician(self, tech_id: str, u: TechnicianUpdate) -> None:
        with self.lock:
            if tech_id not in self.world.techs:
                raise LaneError("Unknown technician.")
            data = u.model_dump(exclude_none=True)
            t = self.world.techs[tech_id]
            if ("shift_start" in data or "shift_end" in data) and \
                    data.get("shift_end", t.shift_end) <= data.get("shift_start", t.shift_start):
                raise LaneError("The shift must end after it starts.")
            if data.get("ev_certified") is False:
                for j in self.world.plan[tech_id]:
                    if JOB_TYPES[self.world.jobs[j].type].get("needs_ev"):
                        raise LaneError("This technician has EV jobs in their bay. Move those first.")
            for world in (self.world, self.baseline):
                for k, v in data.items():
                    setattr(world.techs[tech_id], k, v)
            self.world, self.baseline = self.world.copy(), self.baseline.copy()
            self.refresh()

    def add_technician(self, n: NewTechnician) -> None:
        with self.lock:
            if not n.name.strip() or not n.bay.strip():
                raise LaneError("Give the technician's name and bay.")
            if n.shift_end <= n.shift_start:
                raise LaneError("The shift must end after it starts.")
            tid, k = slug(n.name), 2
            while tid in self.world.techs:
                tid, k = f"{slug(n.name)}-{k}", k + 1
            t = Technician(id=tid, name=n.name.strip(), bay=n.bay.strip(), ev_certified=n.ev_certified,
                           shift_start=n.shift_start, shift_end=n.shift_end)
            w, b = self.world.copy(), self.baseline.copy()
            for world in (w, b):
                world.techs[tid] = t.model_copy()
                world.plan[tid] = []
            self.world, self.baseline = w, b
            self._log("Manager", f"Added {t.name} in {t.bay}" + (", EV-certified." if t.ev_certified else "."))
            self.refresh()

    def remove_technician(self, tech_id: str) -> None:
        with self.lock:
            if tech_id not in self.world.techs:
                raise LaneError("Unknown technician.")
            if len(self.world.techs) == 1:
                raise LaneError("The workshop needs at least one technician.")
            if self.world.plan[tech_id] or self.baseline.plan.get(tech_id):
                raise LaneError(f"{self.world.techs[tech_id].name} still has cars today. Remove or move those first.")
            name = self.world.techs[tech_id].name
            w, b = self.world.copy(), self.baseline.copy()
            for world in (w, b):
                world.techs.pop(tech_id, None)
                world.plan.pop(tech_id, None)
            self.world, self.baseline = w, b
            self._log("Manager", f"Removed {name} from today's roster.")
            self.refresh()

    def set_autopilot(self, on: bool) -> None:
        with self.lock:
            self.autopilot = on

    # ------------------------------------------------------------------ analysis
    def compare(self) -> dict:
        with self.lock:
            a, b = forecast(self.world), forecast(self.baseline)
            surprise = lambda fc, notified: sum(f["p_late"] for j, f in fc["jobs"].items() if j not in notified)  # noqa: E731
            return {
                "rows": [
                    {"label": "Expected late pickups", "without": b["expected_late"], "with": a["expected_late"], "unit": "", "better": "lower"},
                    {"label": "Bay-hours blocked waiting for parts", "without": b["expected_blocked_hours"], "with": a["expected_blocked_hours"], "unit": "h", "better": "lower"},
                    {"label": "Customers surprised by a delay", "without": round(surprise(b, set()), 3), "with": round(surprise(a, self.notified), 3), "unit": "", "better": "lower"},
                    {"label": "Chance every promise is kept", "without": round(b["p_all_on_time"] * 100, 1), "with": round(a["p_all_on_time"] * 100, 1), "unit": "%", "better": "higher"},
                ],
                "events": len(self.events),
                "jobs": {j: {"with": a["jobs"][j]["p_late"], "without": b["jobs"].get(j, {}).get("p_late")}
                         for j in a["jobs"]},
            }

    def what_if(self, tech_id: str, leave_at: float) -> dict:
        with self.lock:
            if tech_id not in self.world.techs:
                raise LaneError("Unknown technician.")
            w = self.world.copy()
            w.techs[tech_id].shift_end = leave_at
            f = forecast(w, n=600)
            worse = []
            for j, x in f["jobs"].items():
                d = x["p_late"] - self.fc["jobs"][j]["p_late"]
                if d > 0.1:
                    worse.append({"job_id": j, "car": w.jobs[j].car, "before": self.fc["jobs"][j]["p_late"], "after": x["p_late"]})
            re, changes, _ = full_replan(w)
            f2 = forecast(re, n=600)
            fixes = []
            for ch in changes[:3]:
                a = ch["action"]
                car = w.jobs[a["job_id"]].car
                fixes.append(f"get the {car}'s parts from the {SISTER_STORE}" if a["kind"] == "transfer"
                             else f"move the {car} to {w.techs[a['to_tech']].name}")
            moved = [w.jobs[j].car for j in re.jobs if re.tech_of(j) and re.tech_of(j) != w.tech_of(j)]
            return {"tech": w.techs[tech_id].name, "leave_at": leave_at, "late_now": self.fc["expected_late"],
                    "late_if": f["expected_late"], "late_after_replan": f2["expected_late"], "worse": worse,
                    "fixes": fixes, "moved": moved[:5]}

    def explain(self, job_id: str) -> dict:
        with self.lock:
            job = self.world.jobs.get(job_id)
            if job is None:
                raise LaneError("Unknown job.")
            f = self.fc["jobs"].get(job_id)
            if f is None:
                return {"job_id": job_id, "summary": f"The {job.car} is no longer on today's schedule ({job.status}).",
                        "factors": [], "decisions": self.decisions.get(job_id, [])}
            tech = self.world.techs[f["tech"]]
            factors = []
            st = self.learned.tech_type(tech.id, job.type)
            if st and st["mean"] > 1.12:
                factors.append(f"{tech.name} takes {st['mean']:.2f}× book time on {type_noun(job.type)} jobs, across {st['n']} past repair orders.")
            elif st and st["mean"] < 0.92:
                factors.append(f"{tech.name} is quick on {type_noun(job.type)} jobs: {st['mean']:.2f}× book time across {st['n']} past repair orders.")
            if job.part:
                if job.part.source == "sister":
                    factors.append(f"The {job.part.name} are coming from the {SISTER_STORE}, due about {fmt(job.part.eta + 0.25)}.")
                elif job.part.confirmed:
                    factors.append(f"{job.part.vendor} has confirmed the {job.part.name} for {fmt(job.part.eta)}.")
                else:
                    s = self.learned.supplier(job.part.vendor)
                    factors.append(f"It needs {job.part.name} from {job.part.vendor}, due {fmt(job.part.eta)}. {job.part.vendor} is more than 30 minutes late {round((1 - s['on_time']) * 100)}% of the time.")
            q = self.world.plan[tech.id]
            i = q.index(job_id)
            if i > 0:
                prev = self.world.jobs[q[i - 1]]
                factors.append(f"It follows the {prev.car} in {tech.bay}, which should finish around {fmt(self.fc['jobs'][prev.id]['plan_end'])}.")
            if f["p_no_show"] > 0.05:
                factors.append(f"Bookings at this time of day no-show {round(self.learned.no_show_rate(job.appointment) * 100)}% of the time.")
            if job.extra_hours:
                factors.append(f"The job has grown by about {round(job.extra_hours * 60)} minutes.")
            if tech.shift_end < 18:
                factors.append(f"{tech.name} leaves at {fmt(tech.shift_end)}.")
            return {
                "job_id": job_id, "car": job.car, "customer": job.customer, "type": JOB_TYPES[job.type]["label"],
                "bay": tech.bay, "technician": tech.name, "promised": job.promised, "p50": f["p50"], "p80": f["p80"],
                "p_late": f["p_late"], "status": job.status, "factors": factors,
                "decisions": self.decisions.get(job_id, []), "customer_notified": job_id in self.notified,
            }

    def bay_explain(self, job_id: str, tech_id: str | None) -> dict:
        """`explain` for a technician: only a car in their own bay, and nothing about a colleague's work."""
        with self.lock:
            if job_id not in self._bay(tech_id):
                raise LaneError("That car isn't in your bay.")
            e = self.explain(job_id)
            others = [t.name for t in self.world.techs.values() if t.id != tech_id]
            # why a car changed bays often compares two technicians' speeds
            e["decisions"] = [d for d in e["decisions"] if "book time" not in d
                              and not any(re.search(rf"\b{re.escape(n)}\b", d, re.IGNORECASE) for n in others)]
            return e

    def learned_summary(self) -> dict:
        L = self.learned
        suppliers = sorted({p.vendor for j in self.world.jobs.values() if (p := j.part)} | {k for k in L.delays})
        return {
            "counts": L.counts,
            "fingerprint": {t.id: {jt: L.tech_type(t.id, jt) for jt in JOB_TYPES} for t in self.world.techs.values()},
            "suppliers": {s: L.supplier(s) for s in suppliers},
            "no_show": {"before_930": L.no_show_early, "after_930": L.no_show_later},
        }

    # ------------------------------------------------------------------ serialisation
    @staticmethod
    def _kpis(fc: dict) -> dict:
        return {"at_risk": sum(1 for f in fc["jobs"].values() if f["p_late"] >= RISK_WATCH), "scheduled": len(fc["jobs"]),
                "expected_late": fc["expected_late"], "blocked_hours": fc["expected_blocked_hours"],
                "p_all_on_time": fc["p_all_on_time"]}

    def overview(self) -> dict:
        """The day in a few numbers, for an admin looking at every workshop at once."""
        with self.lock:
            return {"clock": self.world.clock, "day_kind": self.day_kind, "bays": len(self.world.techs),
                    "cars": len(self.world.jobs), **self._kpis(self.fc)}

    def state(self) -> dict:
        with self.lock:
            w = self.world
            jobs_out = {}
            for jid, j in w.jobs.items():
                d = j.model_dump()
                d["label"] = JOB_TYPES[j.type]["label"]
                d["notified"] = jid in self.notified
                jobs_out[jid] = d
            ks = self.fc
            return {
                "clock": w.clock,
                "autopilot": self.autopilot,
                "technicians": [t.model_dump() for t in w.techs.values()],
                "jobs": jobs_out,
                "plan": w.plan,
                "forecast": ks,
                "kpis": self._kpis(ks),
                "recommendations": [self._describe_rec(r) for r in self.recs],
                "hand_moves": [{"job_id": j, "car": w.jobs[j].car} for j in self._hand_moved()],
                "log": [e.model_dump() for e in self.log[:200]],
                "job_types": JOB_TYPES,
                "sister_store": SISTER_STORE,
                "events": len(self.events),
                "version": self.version,
                "suppliers": sorted(k for k in self.learned.delays if k != SISTER_STORE),
                "day_kind": self.day_kind,
            }

    def _bay(self, tech_id: str | None) -> list[str]:
        """The cars in this technician's bay, in order. Empty if their account isn't linked to today's roster."""
        return list(self.world.plan.get(tech_id, [])) if tech_id in self.world.techs else []

    def bay_state(self, tech_id: str | None) -> dict:
        """The day as one technician sees it: their own bay and the cars in it, and nothing about anyone else's.

        Same shape as `state`, so the screens work with either. It names what a technician gets, rather than what to
        take out, so something added to `state` later stays with the managers until it is added here on purpose."""
        with self.lock:
            s = self.state()
            mine = self._bay(tech_id)
            me = [t for t in s["technicians"] if t["id"] == tech_id]
            fc = forecast(self.world, only=[t["id"] for t in me])
            return {
                "clock": s["clock"], "autopilot": s["autopilot"], "version": s["version"], "day_kind": s["day_kind"],
                "job_types": s["job_types"],
                "sister_store": s["sister_store"], "suppliers": s["suppliers"],  # names only, for reporting a part
                "technicians": me,
                "jobs": {j: s["jobs"][j] for j in mine},
                "plan": {t["id"]: mine for t in me},
                "forecast": fc,
                "kpis": self._kpis(fc),
                # the managers' side of the day
                "recommendations": [], "hand_moves": [], "log": [], "events": 0,
            }

    def _describe_rec(self, r: dict) -> dict:
        a = r["action"]
        job = self.world.jobs[a["job_id"]]
        if a["kind"] == "transfer":
            title = f"Get the {job.car}'s {job.part.name} from the {SISTER_STORE}"
            why = self._transfer_why(job.part, max(self.world.clock, 8.0) + 1.25).rstrip(".")
        elif a["from_tech"] == a["to_tech"]:
            title = f"Re-order {self.world.techs[a['to_tech']].bay}: {job.car} to slot {a['position'] + 1}"
            why = "Keeps the bay working while parts or cars arrive"
        else:
            tf, tt = self.world.techs[a["from_tech"]], self.world.techs[a["to_tech"]]
            title = f"Move the {job.car} from {tf.name} to {tt.name}"
            sf, st = self.learned.tech_type(tf.id, job.type), self.learned.tech_type(tt.id, job.type)
            if sf and st and sf["mean"] - st["mean"] > 0.12:
                why = f"{tt.name} is {st['mean']:.2f}× book time on {type_noun(job.type)} jobs, {tf.name} {sf['mean']:.2f}×"
            else:
                why = f"{tt.bay} has room earlier"
        return {**r, "title": title, "why": why, "car": job.car}
