@echo off
REM Starts Foresight on http://localhost:8000 without Docker.
REM First run: creates the Python environment, installs everything and builds the web app (a few minutes).
setlocal
cd /d "%~dp0"

if not exist backend\.env (
  copy backend\.env.example backend\.env >nul
  echo Created backend\.env. Add your Groq API key there to switch on the language model.
)

cd /d "%~dp0backend"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
  call .venv\Scripts\python -m pip install -q -r requirements.txt
)

cd /d "%~dp0frontend"
if not exist dist (
  if not exist node_modules call npm ci --no-audit --no-fund
  call npm run build
)

cd /d "%~dp0backend"
echo Foresight is starting on http://localhost:8000
REM open the browser once the server answers (it needs 10-30 seconds to learn from the history first)
start "" /min powershell -NoProfile -Command "for($i=0;$i -lt 120;$i++){try{Invoke-WebRequest -UseBasicParsing http://localhost:8000/api/health -TimeoutSec 2 | Out-Null; Start-Process 'http://localhost:8000'; break}catch{Start-Sleep 2}}"
call .venv\Scripts\uvicorn app.main:app --port 8000
