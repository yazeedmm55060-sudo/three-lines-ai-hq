@echo off
rem THREE LINES AI HQ - starts the backend (port 8000) and the interface (port 3000).
rem With Docker: PostgreSQL + pgvector. Without Docker: SQLite preview mode.
setlocal
cd /d "%~dp0"
if defined AIHQ_DRY_RUN (set "RUN=echo [dry-run]") else (set "RUN=")

if not exist "backend\.venv\Scripts\python.exe" (
  echo The backend environment is missing. See README.md, section "First-time setup".
  pause
  exit /b 1
)
if not exist "frontend\node_modules" (
  echo The interface packages are missing. Run:  cd frontend ^&^& npm install
  pause
  exit /b 1
)
if not exist ".env" backend\.venv\Scripts\python.exe scripts\setup_env.py

set "BACKEND_ARGS="
where docker >nul 2>nul
if errorlevel 1 (
  echo Docker is not installed: starting in SQLite preview mode.
  set "BACKEND_ARGS=--sqlite"
) else (
  echo Starting PostgreSQL...
  %RUN% docker compose up -d --wait
  if errorlevel 1 (
    echo PostgreSQL did not start. Is Docker Desktop running? Falling back to SQLite preview mode.
    set "BACKEND_ARGS=--sqlite"
  )
)

%RUN% start "AI HQ backend - port 8000" cmd /k backend\.venv\Scripts\python.exe scripts\dev_backend.py %BACKEND_ARGS%
%RUN% start "AI HQ interface - port 3000" cmd /k "cd frontend && npm run dev"
echo Waiting for the servers to start...
if not defined AIHQ_DRY_RUN timeout /t 10 /nobreak >nul
%RUN% start "" http://localhost:3000
echo.
echo Interface: http://localhost:3000
echo API docs:  http://localhost:8000/docs
echo Close the two server windows to stop the system.
endlocal
