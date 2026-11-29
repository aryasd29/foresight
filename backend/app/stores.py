"""Dealership stores (tenants).

Each store has its own lane: its own technicians, bookings, plan, log and save
file. A signed-in user only ever reaches their own store's lane, because the
store comes from their account, never from the request.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from .engine.history import learn
from .lane import DATA_DIR, Lane

DEFAULT_STORES = [
    {"id": "s01", "name": "Bengaluru North", "start": "sample"},
    {"id": "s02", "name": "Whitefield", "start": "empty"},
]


class Stores:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        cfg = data_dir / "stores.json"
        self.meta = json.loads(cfg.read_text()) if cfg.exists() else DEFAULT_STORES
        self._lanes: dict[str, Lane] = {}
        self._lock = threading.Lock()
        # history is the dealer group's; learning it once is enough for every store in this prototype
        self._learned = learn(DATA_DIR / "history")

    def name(self, store_id: str) -> str:
        return next((s["name"] for s in self.meta if s["id"] == store_id), store_id)

    def lane(self, store_id: str) -> Lane:
        with self._lock:
            if store_id not in self._lanes:
                m = next((s for s in self.meta if s["id"] == store_id), None)
                if m is None:
                    raise KeyError(store_id)
                self._lanes[store_id] = Lane(state_path=self.data_dir / f"state-{store_id}.json",
                                             start=m.get("start", "sample"), learned=self._learned)
            return self._lanes[store_id]
