"""Vercel's way in: every /api request is sent here (see vercel.json) and handled by Foresight's FastAPI app
in backend/app. The website itself (frontend/dist) is served by Vercel directly."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.main import app  # noqa: E402,F401  (Vercel looks for a variable named `app`)
