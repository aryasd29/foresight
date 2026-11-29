"""Security audit trail: sign-ins, refused requests, account changes and AI-proposed actions.

Lane decisions are logged on the lane itself (with who made them). This file
records the access side, one JSON line per entry, append-only.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class AuditTrail:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def record(self, store_id: str | None, user: str | None, action: str, detail: str = "") -> None:
        line = json.dumps({"at": round(time.time(), 3), "store": store_id, "user": user, "action": action, "detail": detail[:500]})
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def recent(self, store_id: str, limit: int = 100) -> list[dict]:
        if not self.path.exists():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines()[::-1]:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("store") == store_id:
                rows.append(r)
                if len(rows) >= limit:
                    break
        return rows
