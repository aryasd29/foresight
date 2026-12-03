"""Foresight API.

Run with:  uvicorn app.main:app --reload  (from the backend folder)

Every /api route except health and sign-in needs a signed-in user. The user's
role decides what they may do (see auth.PERMISSIONS) and their store decides
which lane they see (see stores.py).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .csvio import CsvError, bookings_template, read_bookings, read_technicians

logging.basicConfig(level=os.environ.get("FORESIGHT_LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")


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
from .auth import COOKIE, ROLE_LABEL, SESSION_HOURS, User, from_env, hash_password, verify_password  # noqa: E402
from .lane import Lane, LaneError  # noqa: E402
from .models import (ChatIn, ClockIn, EventIn, LoginIn, MoveIn, NewJob, NewTechnician, NewUser,  # noqa: E402
                     SettingsIn, TechnicianUpdate, UserUpdate, WhatIfIn)
from .stores import Stores  # noqa: E402

DATA = Path(os.environ.get("FORESIGHT_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
DATA.mkdir(parents=True, exist_ok=True)

stores = Stores(DATA)
auth = from_env(DATA)
audit = AuditTrail(DATA / "audit.log")
assistant = ai.create()
SECURE_COOKIE = os.environ.get("FORESIGHT_COOKIE_SECURE", "0").lower() in ("1", "true", "yes")
TECH_EVENTS = {"job_overrun", "part_delay", "part_arrived"}

app = FastAPI(title="Foresight", description="Predictive dispatch for dealership service lanes")


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    if exc.status_code == 403:
        data = auth.sessions.read(request.cookies.get(COOKIE))
        u = auth.users.get(data["uid"]) if data else None
        audit.record(u.store_id if u else None, u.name if u else None, "refused", f"{request.method} {request.url.path}: {exc.detail}")
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def lane_of(user: User) -> Lane:
    return stores.lane(user.store_id)


def _run(user: User, fn, *args):
    lane = lane_of(user)
    try:
        with lane.acting(user.name):
            fn(*args)
            lane.save()
    except (LaneError, CsvError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return lane.state()


view = auth.require("view")
plan = auth.require("plan")
setup = auth.require("setup")


# ------------------------------------------------------------------ health and sign-in
@app.get("/api/health")
def health():
    return {"ok": True, "llm": assistant.available, "provider": assistant.provider.name, "model": assistant.provider.model,
            "demo_login": auth.demo_login}


def _session(response: Response, user: User, how: str) -> dict:
    response.set_cookie(COOKIE, auth.sessions.issue(user), httponly=True, samesite="lax", secure=SECURE_COOKIE,
                        max_age=SESSION_HOURS * 3600, path="/")
    audit.record(user.store_id, user.name, "signed in", how)
    return {"user": user.public(), "store": {"id": user.store_id, "name": stores.name(user.store_id)}}


@app.post("/api/auth/login")
def login(body: LoginIn, response: Response):
    user = auth.users.by_email(body.email)
    if user is None or not verify_password(body.password, user.password_hash):
        audit.record(None, body.email[:80], "failed sign-in")
        raise HTTPException(status_code=401, detail="That email and password don't match an account.")
    return _session(response, user, "password")


@app.get("/api/auth/demo-accounts")
def demo_accounts():
    if not auth.demo_login:
        return []
    return [{"id": u.id, "name": u.name, "role": u.role, "role_label": ROLE_LABEL[u.role], "store": stores.name(u.store_id)}
            for u in auth.users.all()]


@app.post("/api/auth/demo/{user_id}")
def demo_login(user_id: str, response: Response):
    if not auth.demo_login:
        raise HTTPException(status_code=404, detail="Demo sign-in is turned off on this server.")
    user = auth.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="No such demo account.")
    return _session(response, user, "demo account")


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
def me(user: User = Depends(auth.current_user)):
    return {"user": user.public(), "store": {"id": user.store_id, "name": stores.name(user.store_id)}}


# ------------------------------------------------------------------ the lane
@app.get("/api/state")
def get_state(user: User = Depends(view)):
    return lane_of(user).state()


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
        # technicians may report problems on cars in their own bay
        if not (user.can("report_own") and body.kind in TECH_EVENTS and user.tech_id and body.job_id
                and lane.world.tech_of(body.job_id) == user.tech_id):
            raise HTTPException(status_code=403, detail="You can only report problems on cars in your own bay.")
    return _run(user, lane.event, body)


@app.post("/api/settings")
def settings(body: SettingsIn, user: User = Depends(plan)):
    lane = lane_of(user)
    if body.autopilot is not None:
        with lane.acting(user.name):
            lane.set_autopilot(body.autopilot)
            lane._log("Manager", f"Turned automatic fixes {'on' if body.autopilot else 'off'}.")
            lane.save()
    return lane.state()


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
    return _run(user, lane_of(user).remove_technician, tech_id)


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
        with lane.acting(user.name):
            lane.load(techs, jobs, assigned, label=f"uploaded day ({bookings.filename})")
            lane.save()
    except (LaneError, CsvError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return lane.state()


@app.get("/api/day/template.csv", response_class=PlainTextResponse)
def template(user: User = Depends(view)):
    return bookings_template()


@app.get("/api/jobs/{job_id}/explain")
def explain(job_id: str, user: User = Depends(view)):
    try:
        return lane_of(user).explain(job_id)
    except LaneError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/whatif")
def what_if(body: WhatIfIn, user: User = Depends(auth.require("simulate"))):
    try:
        return lane_of(user).what_if(body.tech_id, body.leave_at)
    except LaneError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/compare")
def compare(user: User = Depends(view)):
    return lane_of(user).compare()


@app.get("/api/learned")
def learned(user: User = Depends(view)):
    return lane_of(user).learned_summary()


# ------------------------------------------------------------------ Ask Foresight
@app.post("/api/chat")
def chat(body: ChatIn, user: User = Depends(auth.require("ask"))):
    lane = lane_of(user)
    reply = assistant.chat(user, lane, stores.name(user.store_id), body.message, body.conversation_id)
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
    return {"action": a.public(), "state": lane.state()}


@app.post("/api/assistant/actions/{action_id}/reject")
def reject_action(action_id: str, user: User = Depends(auth.current_user)):
    try:
        a = assistant.actions.reject(action_id, user)
    except ai.ActionError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return {"action": a.public()}


# ------------------------------------------------------------------ accounts (admin)
admin = auth.require("users")


@app.get("/api/users")
def list_users(user: User = Depends(admin)):
    return [u.public() for u in auth.users.all(user.store_id)]


@app.post("/api/users")
def add_user(body: NewUser, user: User = Depends(admin)):
    lane = lane_of(user)
    if body.role == "technician" and (not body.tech_id or body.tech_id not in lane.world.techs):
        raise HTTPException(status_code=400, detail="Pick which technician this account belongs to.")
    uid = "".join(c for c in body.email.split("@")[0].lower() if c.isalnum())[:20] or "user"
    base, k = uid, 2
    while auth.users.get(uid):
        uid, k = f"{base}{k}", k + 1
    try:
        new = auth.users.add(User(id=uid, name=body.name.strip(), email=body.email.strip().lower(), role=body.role,
                                  store_id=user.store_id, tech_id=body.tech_id if body.role == "technician" else None,
                                  password_hash=hash_password(body.password)))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit.record(user.store_id, user.name, "added account", f"{new.email} as {ROLE_LABEL[new.role]}")
    return new.public()


@app.patch("/api/users/{uid}")
def update_user(uid: str, body: UserUpdate, user: User = Depends(admin)):
    target = auth.users.get(uid)
    if target is None or target.store_id != user.store_id:
        raise HTTPException(status_code=404, detail="No such account in your store.")
    if uid == user.id and body.role and body.role != user.role:
        raise HTTPException(status_code=400, detail="You can't change your own role.")
    changes = body.model_dump(exclude_none=True)
    updated = auth.users.update(uid, **changes)
    audit.record(user.store_id, user.name, "changed account", f"{updated.email}: {changes}")
    return updated.public()


@app.delete("/api/users/{uid}")
def delete_user(uid: str, user: User = Depends(admin)):
    target = auth.users.get(uid)
    if target is None or target.store_id != user.store_id:
        raise HTTPException(status_code=404, detail="No such account in your store.")
    if uid == user.id:
        raise HTTPException(status_code=400, detail="You can't remove your own account.")
    auth.users.remove(uid)
    audit.record(user.store_id, user.name, "removed account", target.email)
    return {"ok": True}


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
