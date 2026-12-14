"""Domain models for a dealership service lane.

Times of day are stored as float hours (8.5 == 8:30 AM) internally. The API
accepts and returns the same floats; the frontend formats them.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

JOB_TYPES: dict[str, dict] = {
    "oil": {"label": "Oil service", "noun": "oil service", "book_hours": 1.0},
    "brake": {"label": "Brake pads & discs", "noun": "brake", "book_hours": 2.0},
    "ev": {"label": "EV diagnostics", "noun": "EV diagnostic", "book_hours": 1.5, "needs_ev": True},
    "ac": {"label": "AC repair", "noun": "AC", "book_hours": 2.0},
    "susp": {"label": "Suspension repair", "noun": "suspension", "book_hours": 2.5},
    "trans": {"label": "Transmission service", "noun": "transmission", "book_hours": 3.0},
    "tyre": {"label": "Tyre rotation", "noun": "tyre rotation", "book_hours": 0.75},
}

DAY_START = 8.0
DAY_END = 19.0


class Technician(BaseModel):
    id: str
    name: str
    bay: str
    ev_certified: bool = False
    shift_start: float = 8.0
    shift_end: float = 18.0


class Part(BaseModel):
    name: str
    vendor: str
    eta: float
    source: Literal["vendor", "sister"] = "vendor"
    sister_available: bool = False
    # once a supplier confirms a new time, the remaining uncertainty is small
    confirmed: bool = False


class Job(BaseModel):
    """One repair order (RO) on today's schedule."""

    id: str
    ro_number: str
    car: str
    customer: str
    type: str
    book_hours: float
    appointment: float
    promised: float
    part: Optional[Part] = None
    urgent: bool = False
    arrived: bool = False
    status: Literal["scheduled", "in_progress", "done", "cancelled", "no_show"] = "scheduled"
    fixed_start: Optional[float] = None
    actual_end: Optional[float] = None
    extra_hours: float = 0.0


class LogEntry(BaseModel):
    time: float
    agent: Literal["Forecast", "Dispatch", "Parts", "Customer", "Event", "Manager", "Technician"]
    text: str
    job_ids: list[str] = Field(default_factory=list)
    # who was signed in when this happened (None for the day's automatic set-up)
    by: Optional[str] = None


# ---------- API payloads ----------
class NewJob(BaseModel):
    car: str
    customer: str
    type: str
    appointment: float
    promised: float
    part_name: Optional[str] = None
    part_vendor: Optional[str] = None
    part_eta: Optional[float] = None
    part_sister_available: bool = False
    urgent: bool = False


class NewTechnician(BaseModel):
    name: str
    bay: str
    ev_certified: bool = False
    shift_start: float = 8.0
    shift_end: float = 18.0


class TechnicianUpdate(BaseModel):
    name: Optional[str] = None
    bay: Optional[str] = None
    ev_certified: Optional[bool] = None
    shift_start: Optional[float] = None
    shift_end: Optional[float] = None


# reports that change nothing in the plan by themselves: they are not counted as disruptions
NOTE_KINDS = ("extra_work", "message")


class EventIn(BaseModel):
    kind: Literal["part_delay", "part_arrived", "cancellation", "no_show", "walk_in", "tech_leaves", "job_overrun",
                  "part_needed", "extra_work", "job_start", "job_done", "message"]
    job_id: Optional[str] = None
    tech_id: Optional[str] = None
    new_eta: Optional[float] = None
    at: Optional[float] = None
    extra_hours: Optional[float] = None
    walk_in: Optional[NewJob] = None
    # part_needed: the part and who supplies it (new_eta is when it is due)
    part_name: Optional[str] = Field(None, max_length=80)
    part_vendor: Optional[str] = Field(None, max_length=80)
    # extra_work and message: what the technician found or wants to say
    note: Optional[str] = Field(None, max_length=500)


class Notice(BaseModel):
    """A notification for the people who need to know about a change someone else made."""

    id: int
    at: float                      # real time (seconds since 1970), for "5 min ago"
    clock: float                   # workshop time
    to: str                        # "managers" (managers and admins) or "tech:<technician id>"
    kind: str
    title: str
    text: str
    job_ids: list[str] = Field(default_factory=list)
    by: Optional[str] = None       # name of the person whose action caused it
    by_id: Optional[str] = None    # their account id: never shown to the person who caused it
    by_tech: Optional[str] = None  # their technician id, so an answer can go back to them
    action: Optional[Literal["approve_extra", "acknowledge"]] = None
    data: dict = Field(default_factory=dict)
    handled_by: Optional[str] = None
    handled_at: Optional[float] = None
    resolution: Optional[str] = None
    read_by: list[str] = Field(default_factory=list)


class HandleIn(BaseModel):
    resolution: Literal["approved", "declined", "done"]


class ReadIn(BaseModel):
    ids: Optional[list[int]] = None  # None marks everything read


class ClockIn(BaseModel):
    to: float


class SettingsIn(BaseModel):
    autopilot: Optional[bool] = None


class WhatIfIn(BaseModel):
    tech_id: str
    leave_at: float


class ChatIn(BaseModel):
    message: str = Field(..., max_length=2000)
    conversation_id: Optional[str] = Field(None, max_length=64)


class MoveIn(BaseModel):
    job_id: str
    tech_id: str
    position: Optional[int] = None


class LoginIn(BaseModel):
    email: str = Field(..., max_length=200)
    password: str = Field(..., max_length=200)


class NewUser(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=3, max_length=200)
    role: Literal["admin", "manager", "technician", "viewer"]
    tech_id: Optional[str] = None
    password: str = Field(..., min_length=8, max_length=200)


class SignupIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=3, max_length=200)
    password: str = Field(..., min_length=8, max_length=200)
    workshop: str = Field(..., min_length=2, max_length=60)


class InviteIn(BaseModel):
    role: Literal["admin", "manager", "technician", "viewer"]
    tech_id: Optional[str] = None
    email: Optional[str] = Field(None, max_length=200)


class JoinIn(BaseModel):
    code: str = Field(..., max_length=100)
    name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=3, max_length=200)
    password: str = Field(..., min_length=8, max_length=200)


class ResetIn(BaseModel):
    code: str = Field(..., max_length=100)
    password: str = Field(..., min_length=8, max_length=200)


class PasswordIn(BaseModel):
    current: str = Field(..., max_length=200)
    new: str = Field(..., min_length=8, max_length=200)


class UserUpdate(BaseModel):
    role: Optional[Literal["admin", "manager", "technician", "viewer"]] = None
    tech_id: Optional[str] = None
