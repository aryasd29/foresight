"""Helpers to convert between float hours and clock strings."""
import math


def time_of_day(hours: float) -> float:
    """The same hours, if they are a real time of day. Not-a-number, infinity and times like 99:99 are refused:
    once saved, one of those would stop the whole day from loading."""
    if not (math.isfinite(hours) and 0 <= hours <= 24):
        raise ValueError("Give a time of day between 0:00 and 24:00.")
    return hours


def parse_time(value) -> float:
    """Accept 8.5, "8.5", "08:30", "8:30 AM" or "2:15 PM" and return float hours."""
    if isinstance(value, (int, float)):
        return time_of_day(float(value))
    s = str(value).strip().upper()
    if not s:
        raise ValueError("empty time")
    suffix = None
    for tag in ("AM", "PM"):
        if s.endswith(tag):
            suffix, s = tag, s[: -len(tag)].strip()
    if ":" in s:
        h, m = s.split(":", 1)
        if not 0 <= int(m) < 60:
            raise ValueError("Minutes go from 00 to 59.")
        hours = int(h) + int(m) / 60
    else:
        hours = float(s)
    if suffix == "PM" and hours < 12:
        hours += 12
    if suffix == "AM" and hours >= 12:
        hours -= 12
    return time_of_day(hours)


def fmt(hours: float | None) -> str:
    if hours is None or (isinstance(hours, float) and math.isnan(hours)):
        return "—"
    if hours >= 24:
        return "tomorrow"
    h = int(hours)
    m = round((hours - h) * 60)
    if m == 60:
        h, m = h + 1, 0
    ampm = "PM" if h >= 12 else "AM"
    h12 = h - 12 if h > 12 else h
    return f"{h12}:{m:02d} {ampm}"


def ceil_quarter(hours: float) -> float:
    return math.ceil(hours * 4) / 4
