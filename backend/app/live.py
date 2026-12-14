"""Telling every open screen that something changed.

Three ways, picked once at start (GET /api/live tells the browser which):

* sse       one server that stays running (a laptop, a single host): each screen keeps a connection open to
            /api/stream and the server checks for changes every second.
* supabase  hosted on Vercel, where nothing stays running between requests: after each saved change the
            server posts a short "changed" message to Supabase Realtime, every screen of that workshop is
            listening, and each one asks /api/pulse what changed. The message carries no data, only that
            something changed, and the channel's name is derived from the server's secret key, so only
            signed-in people of that workshop learn it.
* poll      hosted without Supabase: screens ask /api/pulse every few seconds.

Set FORESIGHT_LIVE to sse, supabase or poll to choose one yourself.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

import httpx

log = logging.getLogger("foresight.live")

POLL_EVERY_S = 4


class Live:
    def __init__(self, key: bytes, env: dict | None = None, client: httpx.Client | None = None):
        env = os.environ if env is None else env
        self.key = key
        self.url = (env.get("SUPABASE_URL") or "").strip().rstrip("/")
        # the public key the browser uses to listen (Supabase calls it the anon or publishable key)
        self.public_key = (env.get("SUPABASE_ANON_KEY") or env.get("SUPABASE_PUBLISHABLE_KEY") or "").strip()
        # the server sends with its secret key when it has one
        self.send_key = (env.get("SUPABASE_SECRET_KEY") or env.get("SUPABASE_SERVICE_ROLE_KEY") or self.public_key).strip()
        chosen = (env.get("FORESIGHT_LIVE") or "").strip().lower()
        if chosen not in ("sse", "supabase", "poll"):
            chosen = "supabase" if self.url and self.public_key else "poll" if env.get("VERCEL") else "sse"
        if chosen == "supabase" and not (self.url and self.public_key):
            log.warning("FORESIGHT_LIVE=supabase needs SUPABASE_URL and SUPABASE_ANON_KEY; screens will check every %d s instead.",
                        POLL_EVERY_S)
            chosen = "poll"
        self.mode = chosen
        self._client = client
        log.info("Live updates: %s.", self.mode)

    def channel(self, store_id: str) -> str:
        return "fs-" + hmac.new(self.key, f"live:{store_id}".encode(), hashlib.sha256).hexdigest()[:40]

    def config(self, store_id: str) -> dict:
        """What a signed-in screen of `store_id` needs to listen."""
        if self.mode == "supabase":
            return {"mode": "supabase", "url": self.url, "key": self.public_key, "channel": self.channel(store_id),
                    "every": 30}
        if self.mode == "poll":
            return {"mode": "poll", "every": POLL_EVERY_S}
        return {"mode": "sse"}

    def announce(self, store_id: str, what: str = "day") -> None:
        """Tell the workshop's open screens to check what changed. Never raises: a missed message only means
        screens catch up at their next regular check."""
        if self.mode != "supabase":
            return
        try:
            client = self._client or httpx.Client(timeout=2.5)
            try:
                r = client.post(f"{self.url}/realtime/v1/api/broadcast", headers={"apikey": self.send_key},
                                json={"messages": [{"topic": self.channel(store_id), "event": "changed",
                                                    "payload": {"what": what}, "private": False}]})
            finally:
                if self._client is None:
                    client.close()
            if r.status_code >= 300:
                log.warning("Supabase Realtime refused the update message (%s): %s", r.status_code, r.text[:200])
        except httpx.HTTPError as e:
            log.warning("Could not reach Supabase Realtime: %s", e)
