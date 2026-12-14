"""Dealership stores (tenants).

Each store has its own lane: its own technicians, bookings, plan, log and save
file. A signed-in user only ever reaches their own store's lane, because the
store comes from their account, never from the request.
"""
from __future__ import annotations

import threading
import time

from .db import Database
from .engine.history import learn
from .lane import DATA_DIR, Lane

DEFAULT_STORES = [
    {"id": "s01", "name": "Bengaluru North", "start": "sample"},
    {"id": "s02", "name": "Whitefield", "start": "empty"},
]


class Stores:
    def __init__(self, db: Database):
        self.db = db
        if self.db.one("SELECT 1 FROM stores LIMIT 1") is None:
            with db.transaction() as c:
                c.executemany("INSERT OR IGNORE INTO stores (id, name, start, created) VALUES (?, ?, ?, ?)",
                              [(m["id"], m["name"], m["start"], time.time()) for m in DEFAULT_STORES])
        self._lanes: dict[str, Lane] = {}
        # called with (store_id, rev) after a change to a store's day is saved, to tell open screens
        self.on_saved = None
        self._lock = threading.Lock()
        # history is the dealer group's; learning it once is enough for every store in this prototype
        self._learned = learn(DATA_DIR / "history")

    @property
    def meta(self) -> list[dict]:
        return [dict(r) for r in self.db.all("SELECT id, name, start FROM stores ORDER BY created, id")]

    def create(self, name: str) -> str:
        """A new workshop, for someone signing up. It starts with the sample day, which Setup replaces."""
        with self._lock, self.db.transaction() as c:
            taken = {r["id"] for r in c.execute("SELECT id FROM stores")}
            n = 1
            while f"w{n:03d}" in taken:
                n += 1
            sid = f"w{n:03d}"
            c.execute("INSERT INTO stores (id, name, start, created) VALUES (?, ?, 'sample', ?)",
                      (sid, name.strip(), time.time()))
            return sid

    def exists(self, name: str) -> bool:
        return self.db.one("SELECT 1 FROM stores WHERE lower(trim(name)) = ?", (name.strip().lower(),)) is not None

    def name(self, store_id: str) -> str:
        r = self.db.one("SELECT name FROM stores WHERE id = ?", (store_id,))
        return r["name"] if r else store_id

    def lane(self, store_id: str) -> Lane:
        """The store's day, as last saved. Another copy of the server may have changed it since this copy last
        looked; then it is read again from the database (about 30 ms)."""
        with self._lock:
            lane = self._lanes.get(store_id)
            if lane is None:
                m = self.db.one("SELECT start FROM stores WHERE id = ?", (store_id,))
                if m is None:
                    raise KeyError(store_id)
                lane = self._lanes[store_id] = Lane(db=self.db, store_id=store_id, start=m["start"],
                                                    learned=self._learned)
                lane.on_saved = lambda sid, rev: self.on_saved and self.on_saved(sid, rev)
                return lane
        lane.catch_up()
        return lane
