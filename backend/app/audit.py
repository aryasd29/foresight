"""Security audit trail: sign-ins, refused requests, account changes and AI-proposed actions.

Lane decisions are logged on the lane itself (with who made them). This table records the access side,
one row per entry, and is only ever added to.
"""
from __future__ import annotations

import time

from .db import Database


class AuditTrail:
    def __init__(self, db: Database):
        self.db = db

    def record(self, store_id: str | None, user: str | None, action: str, detail: str = "") -> None:
        self.db.run('INSERT INTO audit (at, store_id, "user", action, detail) VALUES (?, ?, ?, ?, ?)',
                    (round(time.time(), 3), store_id, user, action, detail[:500]))

    def recent(self, store_id: str, limit: int = 100) -> list[dict]:
        rows = self.db.all('SELECT at, store_id, "user", action, detail FROM audit WHERE store_id = ?'
                           " ORDER BY id DESC LIMIT ?", (store_id, limit))
        return [{"at": r["at"], "store": r["store_id"], "user": r["user"], "action": r["action"],
                 "detail": r["detail"]} for r in rows]
