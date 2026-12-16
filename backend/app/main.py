"""Foresight API.

Run with:  uvicorn app.main:app --reload  (from the backend folder)

Every /api route except health and sign-in needs a signed-in user. The user's
role decides what they may do (see auth.PERMISSIONS) and their store decides
which lane they see (see stores.py). An admin runs the whole dealership, and each
of their screens has one of its workshops open (see Auth.current_user).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .csvio import CsvError, bookings_template, read_bookings, read_technicians

logging.basicConfig(level=os.environ.get("FORESIGHT_LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class _DroppedConnection(logging.Filter):
    """On Windows, a browser closing its live-updates connection (a reload, a closed tab) is logged as an
    asyncio error. Nothing is wrong, so it is left out of the log."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.exc_info and isinstance(record.exc_info[1], ConnectionResetError))


logging.getLogger("asyncio").addFilter(_DroppedConnection())


def _load_env() -> None:
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


_load_env()

from . import assistant as ai  # noqa: E402
from .audit import AuditTrail  # noqa: E402
from .auth import (COOKIE, DEMO_IDS, ROLE_LABEL, SESSION_HOURS, Throttle, User, from_env, hash_password,  # noqa: E402
                   password_problem, valid_email, verify_password)
from .lane import Lane, LaneError  # noqa: E402
from .models import (ChatIn, ClockIn, EventIn, HandleIn, InviteIn, JoinIn, LoginIn, MoveIn, NewJob,  # noqa: E402
                     NewTechnician, NewUser, PasswordIn, ReadIn, ResetIn, SettingsIn, SignupIn, StoreIn, TechnicianUpdate,
                     UserUpdate, WhatIfIn, WorkshopIn)
from .db import connect, import_files  # noqa: E402
from .live import Live  # noqa: E402
from .stores import Stores  # noqa: E402

DATA = Path(os.environ.get("FORESIGHT_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))

db = connect(DATA)
if db.kind == "sqlite":
    import_files(db, DATA)  # once: what earlier versions kept in JSON files
stores = Stores(db)
auth = from_env(db)
auth.may_open = stores.together
audit = AuditTrail(db)
assistant = ai.create(db=db)
live = Live(auth.sessions.key)
stores.on_saved = lambda store_id, rev: live.announce(store_id)
# The site is public and each assistant question uses the language model's free allowance, so one visitor can't use it
# all up or fill the database with workshops.
signup_limit = Throttle(int(os.environ.get("FORESIGHT_SIGNUPS_PER_HOUR", "5")), 3600, db)
ask_limit = Throttle(int(os.environ.get("FORESIGHT_QUESTIONS_PER_10_MIN", "30")), 600, db)
# cookies only over https: on by default when hosted on Vercel (always https), off for http://localhost
SECURE_COOKIE = os.environ.get("FORESIGHT_COOKIE_SECURE", "1" if os.environ.get("VERCEL") else "0").lower() in ("1", "true", "yes")
# what a technician may report, always about the cars in their own bay (or themselves, for leaving early)
TECH_EVENTS = {"job_overrun", "part_delay", "part_arrived", "part_needed", "extra_work", "job_start", "job_done",
               "message", "tech_leaves"}

app = FastAPI(title="Foresight", description="Predictive dispatch for dealership service lanes")


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    if exc.status_code == 403:
        data = auth.sessions.read(request.cookies.get(COOKIE))
        u = auth.users.get(data["uid"]) if data else None
        audit.record(u.store_id if u else None, u.name if u else None, "refused", f"{request.method} {request.url.path}: {exc.detail}")
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def _bad_input(request: Request, exc: RequestValidationError):
    """Say what was wrong with the input in one sentence, without sending the input back."""
    said = []
    for e in exc.errors():
        field = next((str(x).replace("_", " ") for x in reversed(e["loc"]) if isinstance(x, str) and x != "body"), "")
        msg = e["msg"].removeprefix("Value error, ")
        said.append(msg if e["type"] == "value_error" or not field else f"{field.capitalize()}: {msg[:1].lower()}{msg[1:]}")
    return JSONResponse({"detail": "; ".join(dict.fromkeys(said)) or "That request could not be read."}, status_code=422)


class RefuseNul:
    """No real address contains a NUL character, and Postgres can't look one up."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and ("\x00" in scope["path"] or b"%00" in scope.get("query_string", b"")):
            return await JSONResponse({"detail": "That address is not valid."}, status_code=400)(scope, receive, send)
        await self.app(scope, receive, send)


app.add_middleware(RefuseNul)


def lane_of(user: User) -> Lane:
    return stores.lane(user.store_id)


def acting(lane: Lane, user: User):
    """Every change goes through here: it records who made it, tells the people it affects and saves the day."""
    return lane.acting(user.name, user.id, user.tech_id, user.role)


def _seen(user: User, lane: Lane) -> dict:
    """The day as this person may see it: the whole workshop, or for a technician only their own bay."""
    return lane.state() if user.can("view_all") else lane.bay_state(user.tech_id)


def _run(user: User, fn, *args):
    lane = lane_of(user)
    try:
        with acting(lane, user):
            fn(*args)
    except (LaneError, CsvError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return _seen(user, lane)


def _visitor(request: Request) -> str:
    """Tells visitors apart by internet address, kept only as a keyed hash. Vercel sets x-real-ip itself, so there it
    can't be faked; anywhere else the header is ignored."""
    ip = (request.headers.get("x-real-ip") if os.environ.get("VERCEL") else None) or (request.client.host if request.client else "")
    return hmac.new(auth.sessions.key, f"visitor:{ip}".encode(), hashlib.sha256).hexdigest()[:24]


def _limit(limit: Throttle, key: str, what: str) -> None:
    wait = limit.take(key)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(status_code=429, detail=f"{what} Try again in {minutes} minute{'s' if minutes != 1 else ''}.")


view = auth.require("view")
view_all = auth.require("view_all")
plan = auth.require("plan")
setup = auth.require("setup")


# ------------------------------------------------------------------ health and sign-in
@app.get("/api/health")
def health():
    return {"ok": True, "llm": assistant.available, "provider": assistant.provider.name, "model": assistant.provider.model,
            "demo_login": auth.demo_login, "signup": auth.signup}


@app.get("/api/keep-awake")
def keep_awake():
    """Vercel calls this once a day (`crons` in vercel.json). One small read is enough to stop Supabase pausing a
    free project nobody has opened for a week."""
    db.one("SELECT id FROM stores LIMIT 1")
    return {"ok": True}


def _whoami(user: User) -> dict:
    """What the screens know about who is signed in: the person, the workshop this screen has open and, for an
    admin, every workshop of the dealership (to switch between them)."""
    return {"user": user.public(), "store": stores.info(user.store_id),
            "workshops": stores.workshops(user.store_id) if user.can("dealership") else []}


def _session(request: Request, response: Response, user: User, how: str) -> dict:
    """Sign `user` in on this browser. Whatever session the browser had before ends here, as on any website:
    one browser is signed in as one person at a time, in every tab."""
    auth.sessions.revoke(request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, auth.sessions.issue(user), httponly=True, samesite="lax", secure=SECURE_COOKIE,
                        max_age=SESSION_HOURS * 3600, path="/")
    audit.record(user.store_id, user.name, "signed in", how)
    return _whoami(user)


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response):
    key = body.email.strip().lower()
    wait = auth.throttle.wait_s(key)
    if wait:
        raise HTTPException(status_code=429, detail=f"Too many wrong passwords. Try again in {max(1, round(wait / 60))} "
                                                    "minutes, or ask your admin for a reset link.")
    user = auth.users.by_email(body.email)
    if user is None or not verify_password(body.password, user.password_hash):
        auth.throttle.fail(key)
        audit.record(user.store_id if user else None, body.email[:80], "failed sign-in")
        raise HTTPException(status_code=401, detail="That email and password don't match an account.")
    auth.throttle.clear(key)
    return _session(request, response, user, "password")


def _new_id(email: str) -> str:
    uid = "".join(c for c in email.split("@")[0].lower() if c.isalnum())[:20] or "user"
    base, k = uid, 2
    while auth.users.get(uid):
        uid, k = f"{base}{k}", k + 1
    return uid


def _check_new_account(email: str, password: str) -> None:
    if not valid_email(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    if auth.users.by_email(email):
        raise HTTPException(status_code=400, detail="Someone with that email already has an account. Sign in instead.")
    if problem := password_problem(password):
        raise HTTPException(status_code=400, detail=problem)


@app.post("/api/auth/signup")
def signup(body: SignupIn, request: Request, response: Response):
    """Create a new dealership: its first workshop and its admin."""
    if not auth.signup:
        raise HTTPException(status_code=403, detail="New workshops can't sign up on this server. Ask your admin for an invite.")
    _check_new_account(body.email, body.password)
    if not body.name.strip() or not body.workshop.strip():
        raise HTTPException(status_code=400, detail="Give your name and your workshop's name.")
    if stores.exists(body.workshop):
        raise HTTPException(status_code=400, detail="A workshop with that name already exists. Ask its admin for an invite.")
    _limit(signup_limit, f"signup:{_visitor(request)}", "Several workshops have just been created from here.")
    sid = stores.create(body.workshop)
    user = auth.users.add(User(id=_new_id(body.email), name=body.name.strip(), email=body.email.strip().lower(),
                               role="admin", store_id=sid, password_hash=hash_password(body.password)))
    audit.record(sid, user.name, "created workshop", body.workshop.strip())
    return _session(request, response, user, "new workshop")


def _link_or_404(code: str, kind: str):
    link = auth.links.find(code)
    if link is None or link.kind != kind:
        what = "invite" if kind == "invite" else "reset link"
        raise HTTPException(status_code=404, detail=f"This {what} has expired or has already been used. Ask your admin for a new one.")
    return link


@app.get("/api/auth/link/{code}")
def link_info(code: str):
    """What a link is for, so the page can say who you are joining or whose password you are setting."""
    link = auth.links.find(code)
    if link is None:
        raise HTTPException(status_code=404, detail="This link has expired or has already been used. Ask your admin for a new one.")
    out = {"kind": link.kind, "store": stores.name(link.store_id), "role": link.role,
           "role_label": ROLE_LABEL.get(link.role or "", None), "email": link.email}
    if link.tech_id:
        lane = stores.lane(link.store_id)
        t = lane.world.techs.get(link.tech_id)
        out["bay"] = f"{t.name}, {t.bay}" if t else None
    if link.kind == "reset" and (u := auth.users.get(link.uid or "")):
        out.update(name=u.name, email=u.email)
    return out


@app.post("/api/auth/join")
def join(body: JoinIn, request: Request, response: Response):
    link = _link_or_404(body.code, "invite")
    if link.email and link.email.lower() != body.email.strip().lower():
        raise HTTPException(status_code=400, detail=f"This invite is for {link.email}. Use that email, or ask for a new invite.")
    _check_new_account(body.email, body.password)
    user = auth.users.add(User(id=_new_id(body.email), name=body.name.strip(), email=body.email.strip().lower(),
                               role=link.role or "viewer", store_id=link.store_id,
                               tech_id=link.tech_id if link.role == "technician" else None,
                               password_hash=hash_password(body.password)))
    auth.links.use(link.id)
    audit.record(link.store_id, user.name, "joined with invite", f"{user.email} as {ROLE_LABEL[user.role]}")
    return _session(request, response, user, "invite")


@app.post("/api/auth/reset")
def reset_password(body: ResetIn, request: Request, response: Response):
    link = _link_or_404(body.code, "reset")
    user = auth.users.get(link.uid or "")
    if user is None:
        raise HTTPException(status_code=404, detail="That account no longer exists.")
    if problem := password_problem(body.password):
        raise HTTPException(status_code=400, detail=problem)
    user = auth.users.update(user.id, password_hash=hash_password(body.password))
    auth.links.use(link.id)
    auth.throttle.clear(user.email.lower())
    audit.record(user.store_id, user.name, "reset password", "with a reset link")
    live.announce(user.store_id, "accounts")
    return _session(request, response, user, "reset link")


@app.post("/api/auth/password")
def change_password(body: PasswordIn, request: Request, response: Response, user: User = Depends(auth.current_user)):
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(status_code=400, detail="Your current password isn't right.")
    if problem := password_problem(body.new):
        raise HTTPException(status_code=400, detail=problem)
    if body.new == body.current:
        raise HTTPException(status_code=400, detail="Choose a password different from the current one.")
    here = user.store_id  # an admin stays in the workshop they have open
    user = auth.users.update(user.id, password_hash=hash_password(body.new)).model_copy(update={"store_id": here})
    audit.record(user.store_id, user.name, "changed password")
    # the old password's sessions (other devices) stop working; this one carries on with a fresh cookie
    out = _session(request, response, user, "after password change")
    live.announce(user.store_id, "accounts")
    return out


@app.get("/api/auth/demo-accounts")
def demo_accounts():
    if not auth.demo_login:
        return []
    # only the built-in demo accounts: never anyone who signed up or was invited
    return [{"id": u.id, "name": u.name, "email": u.email, "role": u.role, "role_label": ROLE_LABEL[u.role],
             "store": "All workshops" if u.can("dealership") else stores.name(u.store_id),
             "needs_password": auth.needs_password(u.id)}
            for u in auth.users.all() if u.id in DEMO_IDS]


@app.post("/api/auth/demo/{user_id}")
def demo_login(user_id: str, request: Request, response: Response):
    if not auth.demo_login:
        raise HTTPException(status_code=404, detail="Demo sign-in is turned off on this server.")
    user = auth.users.get(user_id) if user_id in DEMO_IDS else None
    if user is None:
        raise HTTPException(status_code=404, detail="No such demo account.")
    if auth.needs_password(user.id):
        raise HTTPException(status_code=403, detail=f"{user.name} signs in with a password. Choose Admin on the sign-in page.")
    return _session(request, response, user, "demo account")


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    data = auth.sessions.read(token)
    if data and (u := auth.users.get(data["uid"])):
        audit.record(u.store_id, u.name, "signed out")
    auth.sessions.revoke(token)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(request: Request):
    try:
        user = auth.current_user(request)
    except HTTPException as e:
        user = auth.session_user(request.cookies.get(COOKIE)) if e.status_code == 410 else None
        if user is None:
            raise
        # the workshop this screen had open isn't theirs (or has closed): start again from the admin's own one
    return _whoami(user)


# ------------------------------------------------------------------ the lane
@app.get("/api/state")
def get_state(user: User = Depends(view)):
    return _seen(user, lane_of(user))


@app.post("/api/recommendations/{index}/apply")
def apply_recommendation(index: int, user: User = Depends(plan)):
    return _run(user, lane_of(user).apply_recommendation, index)


@app.post("/api/replan")
def replan(user: User = Depends(plan)):
    return _run(user, lane_of(user).replan)


@app.get("/api/replan/preview")
def replan_preview(user: User = Depends(auth.require("simulate"))):
    from .assistant.lane_tools import preview_plan
    return preview_plan(lane_of(user))


@app.post("/api/moves")
def move(body: MoveIn, user: User = Depends(plan)):
    return _run(user, lane_of(user).move_job, body.job_id, body.tech_id, body.position)


@app.post("/api/plan/undo-moves")
def undo_moves(user: User = Depends(plan)):
    return _run(user, lane_of(user).undo_hand_moves)


@app.post("/api/clock")
def clock(body: ClockIn, user: User = Depends(plan)):
    return _run(user, lane_of(user).advance_clock, body.to)


@app.post("/api/events")
def event(body: EventIn, user: User = Depends(auth.current_user)):
    lane = lane_of(user)
    if not user.can("plan"):
        _check_own_report(lane, user, body)
    return _run(user, lane.event, body)


def _check_own_report(lane: Lane, user: User, body: EventIn) -> None:
    """Technicians may report on the cars in their own bay, and that they themselves have to leave early."""
    if not user.can("report_own") or body.kind not in TECH_EVENTS:
        raise HTTPException(status_code=403, detail="Your role can't report that.")
    if not user.tech_id or user.tech_id not in lane.world.techs:
        raise HTTPException(status_code=403, detail="Your account isn't linked to a bay on today's roster. Ask your admin.")
    if body.kind == "tech_leaves":
        if body.tech_id != user.tech_id:
            raise HTTPException(status_code=403, detail="You can only report that you yourself have to leave.")
        return
    if body.kind == "message" and not body.job_id:
        return
    if body.kind == "message":
        body.tech_id = None  # a technician's message always goes to the managers
    owner = lane.world.tech_of(body.job_id) if body.job_id else None
    if owner != user.tech_id:
        job = lane.world.jobs.get(body.job_id or "")
        # only for a car that was theirs: anything else would let them look up another bay's cars
        if job is not None and owner in lane.world.techs and lane.told(user.tech_id, job.id):
            t = lane.world.techs[owner]
            raise HTTPException(status_code=403, detail=f"The {job.car} is in {t.name}'s bay ({t.bay}), not yours, so "
                                                        f"{t.name} or the service manager reports on it.")
        raise HTTPException(status_code=403, detail="You can only report problems on cars in your own bay.")


# ------------------------------------------------------------------ notifications and live updates
def _who(user: User) -> tuple[str, bool, str | None]:
    return user.id, user.can("plan"), user.tech_id


@app.get("/api/notifications")
def notifications(user: User = Depends(view)):
    return lane_of(user).notices_for(*_who(user))


@app.post("/api/notifications/read")
def read_notifications(body: ReadIn, user: User = Depends(view)):
    lane = lane_of(user)
    lane.mark_read(*_who(user), body.ids)
    return lane.notices_for(*_who(user))


@app.post("/api/notifications/{nid}/handle")
def handle_notification(nid: int, body: HandleIn, user: User = Depends(plan)):
    state = _run(user, lane_of(user).handle_notice, nid, body.resolution)
    return {"state": state, "notifications": lane_of(user).notices_for(*_who(user))}


@app.get("/api/live")
def live_config(user: User = Depends(view)):
    """How this screen hears about changes: see live.py."""
    return live.config(user.store_id)


@app.get("/api/pulse")
def pulse(user: User = Depends(view)):
    """What a screen checks when it hears that something changed: is the day newer than mine, how many
    notifications are unread, and is my account still the same (a 401 means signed out)."""
    lane = lane_of(user)
    return {"version": lane.version, "unread": lane.unread_count(*_who(user)),
            "account": f"{user.store_id}|{user.role}|{user.tech_id or ''}"}


@app.get("/api/stream")
async def stream(request: Request, user: User = Depends(view)):
    """Server-sent events: a message whenever the store's day changes or this person's unread count changes,
    so every open screen stays current without reloading. The browser reconnects by itself if it drops.
    Only used when one server stays running (see live.py); hosted, screens use /api/live instead."""
    if live.mode != "sse":
        raise HTTPException(status_code=409, detail="Live updates come through /api/live on this server.")
    lane = lane_of(user)
    token = request.cookies.get(COOKIE)
    shape = (user.role, user.tech_id)

    async def events():
        yield "retry: 3000\n\n"
        last, idle = None, 0
        while not await request.is_disconnected():
            now = auth.users.get(user.id)
            if now is None or auth.session_user(token) is None:
                yield "event: signout\ndata: {}\n\n"
                return
            # an admin may have any workshop of the dealership open; anyone else only their own
            at_home = now.store_id == user.store_id or (now.can("dealership") and stores.together(now.store_id, user.store_id))
            if (now.role, now.tech_id) != shape or not at_home:
                yield "event: account\ndata: {}\n\n"
                return
            cur = (lane.version, lane.unread_count(*_who(now)))
            if cur != last:
                last, idle = cur, 0
                yield f"data: {json.dumps({'version': cur[0], 'unread': cur[1]})}\n\n"
            else:
                idle += 1
                if idle % 15 == 0:
                    yield ": still here\n\n"  # keeps proxies from closing a quiet connection
            await asyncio.sleep(1)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/settings")
def settings(body: SettingsIn, user: User = Depends(plan)):
    lane = lane_of(user)
    if body.autopilot is not None:
        with acting(lane, user):
            lane.set_autopilot(body.autopilot)
            lane._log("Manager", f"Turned automatic fixes {'on' if body.autopilot else 'off'}.")
    return _seen(user, lane)


@app.post("/api/bookings")
def add_booking(body: NewJob, user: User = Depends(setup)):
    return _run(user, lane_of(user).add_booking, body)


@app.delete("/api/bookings/{job_id}")
def remove_booking(job_id: str, user: User = Depends(setup)):
    return _run(user, lane_of(user).remove_booking, job_id)


@app.patch("/api/technicians/{tech_id}")
def update_technician(tech_id: str, body: TechnicianUpdate, user: User = Depends(setup)):
    return _run(user, lane_of(user).update_technician, tech_id, body)


@app.post("/api/technicians")
def add_technician(body: NewTechnician, user: User = Depends(setup)):
    return _run(user, lane_of(user).add_technician, body)


@app.delete("/api/technicians/{tech_id}")
def remove_technician(tech_id: str, user: User = Depends(setup)):
    state = _run(user, lane_of(user).remove_technician, tech_id)
    # accounts linked to that bay stay, but no longer point at a technician who isn't there
    for u in auth.users.all(user.store_id):
        if u.tech_id == tech_id:
            auth.users.update(u.id, tech_id=None)
            audit.record(user.store_id, user.name, "unlinked account", f"{u.email}: their technician was removed")
    return state


@app.post("/api/day/sample")
def load_sample(user: User = Depends(setup)):
    return _run(user, lane_of(user).load_sample)


@app.post("/api/day/empty")
def load_empty(user: User = Depends(setup)):
    lane = lane_of(user)
    return _run(user, lane.load_empty, list(lane.world.techs.values()))


@app.post("/api/day/upload")
async def upload_day(bookings: UploadFile = File(...), technicians: UploadFile | None = File(None), user: User = Depends(setup)):
    lane = lane_of(user)
    try:
        techs = (read_technicians((await technicians.read()).decode("utf-8-sig")) if technicians
                 else list(lane.world.techs.values()))
        jobs, assigned = read_bookings((await bookings.read()).decode("utf-8-sig"), {t.id for t in techs})
        with acting(lane, user):
            lane.load(techs, jobs, assigned, label=f"uploaded day ({bookings.filename})")
    except (LaneError, CsvError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return _seen(user, lane)


@app.get("/api/day/template.csv", response_class=PlainTextResponse)
def template(user: User = Depends(view)):
    return PlainTextResponse(bookings_template(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="foresight-bookings-template.csv"'})


@app.get("/api/jobs/{job_id}/explain")
def explain(job_id: str, user: User = Depends(view)):
    lane = lane_of(user)
    try:
        return lane.explain(job_id) if user.can("view_all") else lane.bay_explain(job_id, user.tech_id)
    except LaneError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/whatif")
def what_if(body: WhatIfIn, user: User = Depends(auth.require("simulate"))):
    try:
        return lane_of(user).what_if(body.tech_id, body.leave_at)
    except LaneError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/compare")
def compare(user: User = Depends(view_all)):
    return lane_of(user).compare()


@app.get("/api/learned")
def learned(user: User = Depends(view_all)):
    return lane_of(user).learned_summary()


# ------------------------------------------------------------------ Ask Foresight
@app.post("/api/chat")
def chat(body: ChatIn, request: Request, user: User = Depends(auth.require("ask"))):
    # per person and per place: several people may share a demo account
    _limit(ask_limit, f"ask:{user.id}:{_visitor(request)}", "That's a lot of questions in a short time.")
    lane = lane_of(user)
    here = stores.name(user.store_id)
    dealer = ai.Dealership(here, [w["name"] for w in stores.workshops(user.store_id) if w["id"] != user.store_id],
                           (lambda: list_workshops(user)) if user.can("dealership") else None)
    reply = assistant.chat(user, lane, here, body.message, body.conversation_id, dealer)
    for p in reply["pending_actions"]:
        audit.record(user.store_id, user.name, "assistant proposed", p["summary"])
    return reply


@app.post("/api/assistant/actions/{action_id}/confirm")
def confirm_action(action_id: str, user: User = Depends(auth.current_user)):
    lane = lane_of(user)
    try:
        a = assistant.actions.confirm(action_id, user, lane)
    except ai.ActionError as e:
        if e.status == 403:
            raise HTTPException(status_code=403, detail=str(e)) from e
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    audit.record(user.store_id, user.name, "applied assistant suggestion", a.summary)
    return {"action": a.public(), "state": _seen(user, lane)}


@app.post("/api/assistant/actions/{action_id}/reject")
def reject_action(action_id: str, user: User = Depends(auth.current_user)):
    try:
        a = assistant.actions.reject(action_id, user)
    except ai.ActionError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return {"action": a.public()}


# ------------------------------------------------------------------ the dealership (admin)
dealership = auth.require("dealership")


@app.get("/api/workshops")
def list_workshops(user: User = Depends(dealership)):
    """Every workshop of the dealership: how its day looks now, and who runs it."""
    out = []
    for w in stores.workshops(user.store_id):
        people = auth.users.all(w["id"])
        out.append({**stores.info(w["id"]), **stores.lane(w["id"]).overview(),
                    "managers": [u.name for u in people if u.role == "manager"],
                    "technicians": sum(u.role == "technician" for u in people),
                    "people": sum(u.role != "admin" for u in people)})
    return out


@app.post("/api/workshops")
def add_workshop(body: WorkshopIn, request: Request, user: User = Depends(dealership)):
    """One more workshop in the admin's dealership."""
    name = body.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Give the workshop a name of at least 2 characters.")
    if stores.exists(name):
        raise HTTPException(status_code=400, detail="Another workshop already has that name.")
    _limit(signup_limit, f"signup:{_visitor(request)}", "Several workshops have just been created from here.")
    sid = stores.create(name, body.start, beside=user.store_id)
    audit.record(sid, user.name, "created workshop", name)
    _tell_dealership(user.store_id)
    return stores.info(sid)


@app.delete("/api/workshops/{store_id}")
def close_workshop(store_id: str, user: User = Depends(dealership)):
    """Take a workshop off the list. Only once nobody works there, so no one loses their sign-in by surprise."""
    if not stores.together(user.store_id, store_id):
        raise HTTPException(status_code=404, detail="No such workshop in your dealership.")
    if stores.info(store_id)["demo"]:
        raise HTTPException(status_code=403, detail="The demo workshops can't be closed.")
    others = [w["id"] for w in stores.workshops(store_id) if w["id"] != store_id]
    if not others:
        raise HTTPException(status_code=400, detail="This is your only workshop, so it can't be closed.")
    with db.transaction():
        staff = auth.users.all(store_id)
        if any(u.role != "admin" for u in staff):
            raise HTTPException(status_code=400, detail="People still work there. Move or remove them first, in People.")
        for u in staff:  # admins whose account was made there carry on from another workshop
            auth.users.update(u.id, store_id=others[0])
        for link in auth.links.pending(store_id):
            auth.links.use(link.id)
        stores.close(store_id)
    audit.record(others[0], user.name, "closed workshop", stores.name(store_id))
    _tell_dealership(others[0], store_id)
    return {"ok": True}


def _tell_dealership(store_id: str, *also: str) -> None:
    """Something changed that screens in every workshop of the dealership may show."""
    for sid in {w["id"] for w in stores.workshops(store_id)} | set(also):
        live.announce(sid, "accounts")


# ------------------------------------------------------------------ accounts (admin)
admin = auth.require("users")


@app.patch("/api/store")
def rename_store(body: StoreIn, user: User = Depends(admin)):
    """An admin renames the workshop they have open. The demo workshops keep their names, which the walkthrough relies on."""
    if stores.info(user.store_id)["demo"]:
        raise HTTPException(status_code=403, detail="The demo workshops keep their names. Create your own workshop to rename it.")
    old, new = stores.name(user.store_id), body.name.strip()
    if len(new) < 2:
        raise HTTPException(status_code=400, detail="Give the workshop a name of at least 2 characters.")
    if new != old:
        try:
            stores.rename(user.store_id, new)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        audit.record(user.store_id, user.name, "renamed workshop", f"{old} to {new}")
        _tell_dealership(user.store_id)
    return _whoami(user)


def _person(uid: str, user: User) -> User:
    """An account in this admin's dealership."""
    target = auth.users.get(uid)
    if target is None or not stores.together(user.store_id, target.store_id):
        raise HTTPException(status_code=404, detail="No such account in your dealership.")
    return target


def _tell(target: User, *also: str) -> None:
    """Have this person's open screens check their account. An admin's may be in any workshop."""
    if target.can("dealership"):
        _tell_dealership(target.store_id, *also)
    else:
        for sid in {target.store_id, *also}:
            live.announce(sid, "accounts")


@app.get("/api/users")
def list_users(user: User = Depends(admin)):
    """Everyone who works in the open workshop, and the dealership's admins, who cover all of them."""
    admins = [u for w in stores.workshops(user.store_id) for u in auth.users.all(w["id"]) if u.role == "admin"]
    return [u.public() for u in admins + [u for u in auth.users.all(user.store_id) if u.role != "admin"]]


@app.post("/api/users")
def add_user(body: NewUser, user: User = Depends(admin)):
    lane = lane_of(user)
    if body.role == "technician" and (not body.tech_id or body.tech_id not in lane.world.techs):
        raise HTTPException(status_code=400, detail="Pick which technician this account belongs to.")
    _check_new_account(body.email, body.password)
    try:
        new = auth.users.add(User(id=_new_id(body.email), name=body.name.strip(), email=body.email.strip().lower(), role=body.role,
                                  store_id=user.store_id, tech_id=body.tech_id if body.role == "technician" else None,
                                  password_hash=hash_password(body.password)))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit.record(user.store_id, user.name, "added account", f"{new.email} as {ROLE_LABEL[new.role]}")
    return new.public()


@app.patch("/api/users/{uid}")
def update_user(uid: str, body: UserUpdate, user: User = Depends(admin)):
    target = _person(uid, user)
    if uid == user.id and body.role and body.role != user.role:
        raise HTTPException(status_code=400, detail="You can't change your own role.")
    role, store_id, tech_id = body.role or target.role, target.store_id, None
    if role != "admin":
        if target.role == "admin":
            store_id = user.store_id  # they covered every workshop; now they work in the one on screen
        if body.store_id:
            if not stores.together(user.store_id, body.store_id):
                raise HTTPException(status_code=404, detail="No such workshop in your dealership.")
            store_id = body.store_id
    if role == "technician":
        if body.tech_id and body.tech_id not in stores.lane(store_id).world.techs:
            raise HTTPException(status_code=400, detail=f"No such technician at {stores.name(store_id)}.")
        # a bay belongs to a workshop: someone who moves gets a new one there
        tech_id = body.tech_id or (target.tech_id if store_id == target.store_id else None)
    updated = auth.users.update(uid, role=role, store_id=store_id, tech_id=tech_id)
    said = f"{updated.email}: {ROLE_LABEL[role]}" + (f", {tech_id}'s bay" if tech_id else "")
    if store_id != target.store_id:
        said += f", moved from {stores.name(target.store_id)} to {stores.name(store_id)}"
        audit.record(target.store_id, user.name, "changed account", said)
    audit.record(store_id, user.name, "changed account", said)
    _tell(target, store_id)
    return updated.public()


@app.delete("/api/users/{uid}")
def delete_user(uid: str, user: User = Depends(admin)):
    target = _person(uid, user)
    if uid == user.id:
        raise HTTPException(status_code=400, detail="You can't remove your own account.")
    auth.users.remove(uid)
    audit.record(user.store_id if target.can("dealership") else target.store_id, user.name, "removed account", target.email)
    _tell(target)
    return {"ok": True}


def _invite_out(x, code: str | None = None) -> dict:
    out = {"id": x.id, "role": x.role, "role_label": ROLE_LABEL.get(x.role or "", ""), "tech_id": x.tech_id,
           "email": x.email, "created_by": x.created_by, "expires": x.expires}
    if code:
        out["path"] = f"/join/{code}"
    return out


@app.get("/api/invites")
def list_invites(user: User = Depends(admin)):
    """Invites to the open workshop, and any to become an admin of the dealership."""
    return [_invite_out(x) for w in stores.workshops(user.store_id) for x in auth.links.pending(w["id"])
            if w["id"] == user.store_id or x.role == "admin"]


@app.post("/api/invites")
def make_invite(body: InviteIn, user: User = Depends(admin)):
    lane = lane_of(user)
    if body.role == "technician" and (not body.tech_id or body.tech_id not in lane.world.techs):
        raise HTTPException(status_code=400, detail="Pick which technician's bay this person works in.")
    email = (body.email or "").strip().lower() or None
    if email and not valid_email(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address, or leave it empty.")
    if email and auth.users.by_email(email):
        raise HTTPException(status_code=400, detail="Someone with that email already has an account.")
    link, code = auth.links.make("invite", user.store_id, user.name, role=body.role, email=email,
                                 tech_id=body.tech_id if body.role == "technician" else None)
    audit.record(user.store_id, user.name, "made invite", f"{ROLE_LABEL[body.role]}" + (f" for {email}" if email else ""))
    return _invite_out(link, code)


@app.delete("/api/invites/{link_id}")
def cancel_invite(link_id: str, user: User = Depends(admin)):
    if not any(auth.links.remove(link_id, w["id"]) for w in stores.workshops(user.store_id)):
        raise HTTPException(status_code=404, detail="No such invite.")
    audit.record(user.store_id, user.name, "cancelled invite")
    return {"ok": True}


@app.post("/api/users/{uid}/reset-link")
def make_reset_link(uid: str, user: User = Depends(admin)):
    target = _person(uid, user)
    link, code = auth.links.make("reset", target.store_id, user.name, uid=uid)
    audit.record(target.store_id, user.name, "made reset link", target.email)
    return {"path": f"/reset/{code}", "expires": link.expires, "name": target.name}


@app.get("/api/audit")
def get_audit(user: User = Depends(admin)):
    return audit.recent(user.store_id)


# ------------------------------------------------------------------ the built frontend
DIST = Path(os.environ.get("FORESIGHT_FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        f = (DIST / path).resolve()
        if path and f.is_file() and DIST.resolve() in f.parents:
            return FileResponse(f)
        # the page names the hashed bundles, so it must be re-checked or a rebuild never reaches the browser
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
