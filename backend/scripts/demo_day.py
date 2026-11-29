"""Replays the five-minute demo from the README through the API and prints the with/without comparison.

    cd backend && python -m scripts.demo_day

The numbers in the README's "Business impact" section come from this script. It uses a temporary
data folder, so it never touches your saved day.
"""
import os
import tempfile

os.environ["FORESIGHT_DATA_DIR"] = tempfile.mkdtemp(prefix="foresight-demo-")
os.environ.setdefault("FORESIGHT_AI_PROVIDER", "none")
os.environ.setdefault("FORESIGHT_LOG_LEVEL", "ERROR")
os.environ["FORESIGHT_DEMO_LOGIN"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def step(r):
    r.raise_for_status()
    return r.json()


def main() -> None:
    c = TestClient(app)
    c.post("/api/auth/demo/neha").raise_for_status()
    c.post("/api/day/sample").raise_for_status()

    s = step(c.post("/api/replan"))                                 # 2. Optimise today's plan, Apply
    s = step(c.post("/api/clock", json={"to": 9.0}))               # 3. +1 h
    s = step(c.post("/api/events", json={"kind": "part_delay", "job_id": "ro-51004", "new_eta": 12.5}))  # 4. Creta's part is late
    s = step(c.post("/api/events", json={"kind": "walk_in", "walk_in": {                                # 5. an urgent EV walk-in
        "car": "Ioniq 5", "customer": "Mr. Shah", "type": "ev", "appointment": 0, "promised": 12.5, "urgent": True}}))
    print(f"Clock {s['clock']:.2f} h, {s['events']} disruptions reported, {s['kpis']['scheduled']} cars on the plan\n")
    print(f"{'':40}{'without':>10}{'with':>10}")
    for r in step(c.get("/api/compare"))["rows"]:
        print(f"{r['label']:40}{r['without']:>10.1f}{r['with']:>10.1f}")


if __name__ == "__main__":
    main()
