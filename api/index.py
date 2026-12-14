"""Vercel's way in: every /api request is sent here (see vercel.json) and handled by Foresight's FastAPI app
in backend/app. The website itself (frontend/dist) is served by Vercel directly.

If the app can't start (most often: DATABASE_URL is wrong, or the database is paused), every API request
answers 503 with the reason, without any password, instead of Vercel's bare "server error"."""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

try:
    from app.main import app  # noqa: E402,F401  (Vercel looks for a variable named `app`)
except Exception as exc:  # noqa: BLE001
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from app.db import DatabaseUnreachable, _without_secrets

    logging.getLogger("foresight").exception("Foresight could not start")
    if isinstance(exc, DatabaseUnreachable):
        reason = str(exc)
    else:
        import os
        reason = _without_secrets(f"{type(exc).__name__}: {exc}", os.environ.get("DATABASE_URL", ""))
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def not_started(path: str):
        return JSONResponse({"detail": f"Foresight's server could not start. {reason}"}, status_code=503)
