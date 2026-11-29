"""Read today's technicians and bookings from CSV files (a DMS export)."""
from __future__ import annotations

import csv
import io
import re

from .models import JOB_TYPES, Job, Part, Technician
from .timeutil import parse_time

TRUTHY = {"yes", "y", "true", "1"}

BOOKING_COLUMNS = ["ro_number", "car", "customer", "job_type", "appointment", "promised", "technician_id",
                   "part_name", "part_supplier", "part_eta", "sister_store_has_part"]
TECH_COLUMNS = ["technician_id", "name", "bay", "ev_certified", "shift_start", "shift_end"]


class CsvError(ValueError):
    pass


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "item"


def read_technicians(text: str) -> list[Technician]:
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise CsvError("The technicians file has no rows.")
    missing = [c for c in ("name", "bay") if c not in rows[0]]
    if missing:
        raise CsvError(f"The technicians file is missing columns: {', '.join(missing)}.")
    out = []
    for i, r in enumerate(rows, start=2):
        try:
            out.append(Technician(
                id=(r.get("technician_id") or slug(r["name"])).strip(),
                name=r["name"].strip(),
                bay=r["bay"].strip(),
                ev_certified=(r.get("ev_certified") or "").strip().lower() in TRUTHY,
                shift_start=parse_time(r.get("shift_start") or "08:00"),
                shift_end=parse_time(r.get("shift_end") or "18:00"),
            ))
        except Exception as e:  # noqa: BLE001
            raise CsvError(f"Technicians row {i}: {e}") from e
    return out


def read_bookings(text: str, tech_ids: set[str]) -> tuple[list[Job], dict[str, str]]:
    """Return jobs and the technician each was booked with (may be blank)."""
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise CsvError("The bookings file has no rows.")
    missing = [c for c in ("car", "customer", "job_type", "appointment", "promised") if c not in rows[0]]
    if missing:
        raise CsvError(f"The bookings file is missing columns: {', '.join(missing)}.")
    jobs, assigned = [], {}
    for i, r in enumerate(rows, start=2):
        jt = (r["job_type"] or "").strip().lower()
        if jt not in JOB_TYPES:
            raise CsvError(f"Bookings row {i}: job type '{r['job_type']}' is not one of {', '.join(JOB_TYPES)}.")
        try:
            appt, prom = parse_time(r["appointment"]), parse_time(r["promised"])
        except Exception as e:  # noqa: BLE001
            raise CsvError(f"Bookings row {i}: could not read a time ({e}). Use 24-hour HH:MM such as 14:30.") from e
        if prom <= appt:
            raise CsvError(f"Bookings row {i}: the promised time must be after the appointment.")
        ro = (r.get("ro_number") or f"RO-{50000 + i}").strip()
        part = None
        if (r.get("part_name") or "").strip():
            if not (r.get("part_eta") or "").strip():
                raise CsvError(f"Bookings row {i}: a part is listed without a part_eta.")
            part = Part(
                name=r["part_name"].strip(),
                vendor=(r.get("part_supplier") or "Unknown supplier").strip(),
                eta=parse_time(r["part_eta"]),
                sister_available=(r.get("sister_store_has_part") or "").strip().lower() in TRUTHY,
            )
        jid = slug(f"{ro}")
        jobs.append(Job(id=jid, ro_number=ro, car=r["car"].strip(), customer=r["customer"].strip(), type=jt,
                        book_hours=JOB_TYPES[jt]["book_hours"], appointment=appt, promised=prom, part=part))
        tid = (r.get("technician_id") or "").strip()
        if tid and tid in tech_ids:
            assigned[jid] = tid
    return jobs, assigned


def bookings_template() -> str:
    return ",".join(BOOKING_COLUMNS) + "\nRO-60001,Creta,Mrs. Rao,brake,08:30,12:15,meena,brake pads,QuickSpares,09:15,yes\n"
