#!/usr/bin/env bash
# Starts Foresight on http://localhost:8000 without Docker.
# First run: creates the Python environment, installs everything and builds the web app (a few minutes).
set -e
cd "$(dirname "$0")"
ROOT="$(pwd)"

if [ ! -f backend/.env ]; then
  cp backend/.env.example backend/.env
  echo "Created backend/.env. Add your Groq API key there to switch on the language model."
fi

cd "$ROOT/backend"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

cd "$ROOT/frontend"
if [ ! -d dist ]; then
  [ -d node_modules ] || npm ci --no-audit --no-fund
  npm run build
fi

cd "$ROOT/backend"
echo "Foresight is starting on http://localhost:8000 (give it 10-30 seconds before opening the page)"
exec .venv/bin/uvicorn app.main:app --port 8000
