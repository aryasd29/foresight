"""Vercel's way in: every /api request is sent here (see vercel.json) and handled by Foresight's FastAPI app
in backend/app. The website itself (frontend/dist) is served by Vercel directly.

If the app can't start (most often: DATABASE_URL is wrong, or the database is paused), every API request
answers 503 with the reason, without any password, instead of Vercel's bare "server error"."""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))



def _not_started(exc: Exception):
    """A stand-in app that answers every request with why the real one couldn't start."""
    import os

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from app.db import DatabaseUnreachable, _without_secrets

    logging.getLogger("foresight").exception("Foresight could not start")
    reason = str(exc) if isinstance(exc, DatabaseUnreachable) else \
        _without_secrets(f"{type(exc).__name__}: {exc}", os.environ.get("DATABASE_URL", ""))
    stand_in = FastAPI()

    @stand_in.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def not_started(path: str):
        return JSONResponse({"detail": f"Foresight's server could not start. {reason}"}, status_code=503)

    return stand_in


try:
    from app.main import app as _foresight
except Exception as exc:  # noqa: BLE001
    _foresight = _not_started(exc)

# Vercel looks for a top-level variable named `app`
app = _foresight
