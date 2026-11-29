"""Historical data: synthetic generation and learning.

Foresight learns three things from a dealership's history:

* how long each technician actually takes on each job type, relative to book time
* how late each parts supplier (and the sister store transfer) delivers
* how often customers fail to show up, by time of day

The learner keeps the *empirical distributions* (sorted samples), so the
Monte Carlo simulator can draw realistic outcomes including the long tails.
"""
from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..models import JOB_TYPES

SISTER_STORE = "Hebbal store"
NO_SHOW_SPLIT = 9.5  # bookings before 9:30 AM behave differently

# Hidden "true" behaviour used ONLY to synthesise history for the demo.
_TRUE_RATIOS = {
    "ravi": {"_": (1.0, 0.15), "ev": (0.92, 0.12)},
    "meena": {"_": (1.0, 0.18), "brake": (1.38, 0.32), "ac": (0.88, 0.14)},
    "arjun": {"_": (1.05, 0.18), "trans": (0.82, 0.12)},
    "divya": {"_": (0.95, 0.16), "ac": (1.3, 0.28), "brake": (0.88, 0.12)},
    "kiran": {"_": (1.02, 0.18), "tyre": (0.8, 0.1), "brake": (1.15, 0.24)},
}
_EV_TECHS = {"ravi"}
_VENDORS = {"QuickSpares": "unreliable", "Metro Parts": "mid", "OEM Central": "good"}


def generate_history(out_dir: Path, seed: int = 7, n_ros: int = 3000) -> None:
    """Write synthetic history CSVs that look like a DMS export."""
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    types = list(JOB_TYPES)
    techs = list(_TRUE_RATIOS)

    with open(out_dir / "repair_orders.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ro_number", "technician_id", "job_type", "book_hours", "actual_hours"])
        for i in range(n_ros):
            tech = rng.choice(techs)
            jt = rng.choice(types)
            while JOB_TYPES[jt].get("needs_ev") and tech not in _EV_TECHS:
                jt = rng.choice(types)
            mean, sd = _TRUE_RATIOS[tech].get(jt, _TRUE_RATIOS[tech]["_"])
            ratio = max(0.5, mean * math.exp(sd * rng.gauss(0, 1) - sd * sd / 2))
            book = JOB_TYPES[jt]["book_hours"]
            w.writerow([f"RO-{40000 + i}", tech, jt, book, round(book * ratio, 2)])

    with open(out_dir / "parts_deliveries.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["supplier", "delay_hours"])
        for _ in range(900):
            v = rng.choice(list(_VENDORS))
            q = _VENDORS[v]
            if q == "unreliable":
                d = 1.2 + rng.expovariate(1 / 1.4) if rng.random() < 0.4 else max(0, 0.15 + 0.2 * rng.gauss(0, 1))
            elif q == "mid":
                d = 0.5 + rng.random() * 1.5 if rng.random() < 0.18 else max(0, 0.1 + 0.15 * rng.gauss(0, 1))
            else:
                d = 0.5 + rng.random() if rng.random() < 0.05 else max(0, 0.05 + 0.1 * rng.gauss(0, 1))
            w.writerow([v, round(d, 2)])
        for _ in range(300):
            w.writerow([SISTER_STORE, round(max(0, 0.1 + 0.15 * rng.gauss(0, 1)), 2)])

    with open(out_dir / "appointments.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["appointment_hour", "no_show"])
        for _ in range(2600):
            h = 8 + rng.randrange(18) / 2
            w.writerow([h, int(rng.random() < (0.11 if h < NO_SHOW_SPLIT else 0.04))])


@dataclass
class Learned:
    ratios: dict[tuple[str, str], np.ndarray] = field(default_factory=dict)
    ratios_by_type: dict[str, np.ndarray] = field(default_factory=dict)
    delays: dict[str, np.ndarray] = field(default_factory=dict)
    no_show_early: float = 0.08
    no_show_later: float = 0.04
    counts: dict[str, int] = field(default_factory=dict)

    # ---- sampling helpers used by the simulator ----
    def ratio_samples(self, tech_id: str, job_type: str) -> np.ndarray:
        arr = self.ratios.get((tech_id, job_type))
        if arr is not None and len(arr) >= 8:
            return arr
        if job_type in self.ratios_by_type:
            return self.ratios_by_type[job_type]
        return np.array([1.0])

    def delay_samples(self, supplier: str) -> np.ndarray:
        if supplier in self.delays:
            return self.delays[supplier]
        # unknown supplier: assume the average across all suppliers
        all_d = np.concatenate([v for k, v in self.delays.items() if k != SISTER_STORE]) if self.delays else np.array([0.0])
        return np.sort(all_d)

    def no_show_rate(self, appointment: float) -> float:
        return self.no_show_early if appointment < NO_SHOW_SPLIT else self.no_show_later

    # ---- summaries for explanations and the UI ----
    def tech_type(self, tech_id: str, job_type: str) -> dict | None:
        arr = self.ratios.get((tech_id, job_type))
        if arr is None or len(arr) < 8:
            return None
        return {"mean": float(arr.mean()), "p90": float(np.quantile(arr, 0.9)), "n": int(len(arr))}

    def supplier(self, name: str) -> dict:
        arr = self.delay_samples(name)
        return {
            "on_time": float((arr <= 0.5).mean()),
            "median": float(np.median(arr)),
            "p90": float(np.quantile(arr, 0.9)),
            "n": int(len(arr)),
        }


def learn(history_dir: Path) -> Learned:
    L = Learned()
    by_key: dict[tuple[str, str], list[float]] = {}
    by_type: dict[str, list[float]] = {}
    with open(history_dir / "repair_orders.csv") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        ratio = float(r["actual_hours"]) / float(r["book_hours"])
        by_key.setdefault((r["technician_id"], r["job_type"]), []).append(ratio)
        by_type.setdefault(r["job_type"], []).append(ratio)
    L.ratios = {k: np.sort(np.array(v)) for k, v in by_key.items()}
    L.ratios_by_type = {k: np.sort(np.array(v)) for k, v in by_type.items()}

    delays: dict[str, list[float]] = {}
    with open(history_dir / "parts_deliveries.csv") as f:
        parts = list(csv.DictReader(f))
    for r in parts:
        delays.setdefault(r["supplier"], []).append(float(r["delay_hours"]))
    L.delays = {k: np.sort(np.array(v)) for k, v in delays.items()}

    with open(history_dir / "appointments.csv") as f:
        appts = list(csv.DictReader(f))
    early = [int(a["no_show"]) for a in appts if float(a["appointment_hour"]) < NO_SHOW_SPLIT]
    later = [int(a["no_show"]) for a in appts if float(a["appointment_hour"]) >= NO_SHOW_SPLIT]
    if early:
        L.no_show_early = sum(early) / len(early)
    if later:
        L.no_show_later = sum(later) / len(later)
    L.counts = {"repair_orders": len(rows), "parts_deliveries": len(parts), "appointments": len(appts)}
    return L
