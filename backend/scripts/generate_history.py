"""Regenerate the synthetic dealership history used by the demo.

    python -m scripts.generate_history

Replace the files in data/sample/history with a real DMS export in the same
columns to make Foresight learn from a real dealership.
"""
from pathlib import Path

from app.engine.history import generate_history

if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "data" / "sample" / "history"
    generate_history(out)
    print(f"Wrote synthetic history to {out}")
