@echo off
:: ============================================================================
::  RAG Job Agent — start all services
::  Path-independent: uses %~dp0 (this script's own folder), so it works on
::  ANY laptop without editing. No hardcoded usernames.
:: ============================================================================

:: %~dp0 = full path to THIS rag-resume-agent\ folder (with trailing backslash)
set "BACKEND=%~dp0"
set "WEBDIR=%~dp0..\Web"

cd /d "%BACKEND%"

echo ============================================================
echo   RAG Job Agent - Starting All Services
echo   Backend : %BACKEND%
echo   Web     : %WEBDIR%
echo ============================================================

:: ── 1. MCP Servers (Tool Layer) ──────────────────────────────
echo [1/5] Starting MCP Servers...
start "Job MCP     :6002" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && python -m app.mcp_servers.job_server"
start "Resume MCP  :6003" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && python -m app.mcp_servers.resume_server"
start "Outreach MCP:6004" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && python -m app.mcp_servers.outreach_server"
timeout /t 5 /nobreak > nul

:: ── 2. A2A Agents (Logic Layer) ──────────────────────────────
echo [2/5] Starting A2A Agents...
start "Job Agent     :5002" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && python -m app.a2a_agents.job_agent.server"
start "Resume Agent  :5003" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && python -m app.a2a_agents.resume_agent.server"
start "Outreach Agent:5004" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && python -m app.a2a_agents.outreach_agent.server"
timeout /t 10 /nobreak > nul

:: ── 3. FastAPI Orchestrator ───────────────────────────────────
echo [3/5] Starting FastAPI Orchestrator...
start "FastAPI :8000" cmd /k "cd /d "%BACKEND%" && venv\Scripts\activate && uvicorn app.main:app --reload --port 8000"
timeout /t 5 /nobreak > nul

:: ── 4. React Frontend ─────────────────────────────────────────
echo [4/5] Starting React Frontend...
start "React UI :5173" cmd /k "cd /d "%WEBDIR%" && npm run dev"

:: ── 5. LinkedIn Worker (manual trigger) ──────────────────────
echo [5/5] LinkedIn Worker is scheduled (every 30 min via APScheduler).
echo       To run it manually: python -m app.workers.linkedin_worker

echo.
echo ============================================================
echo   All services starting. Wait ~15 seconds for full boot.
echo ============================================================
echo.
echo   MCP Servers    : :6002  :6003  :6004
echo   A2A Agents     : :5002  :5002  :5004
echo   FastAPI API    : http://127.0.0.1:8000
echo   React UI       : http://localhost:5173
echo   API Docs       : http://127.0.0.1:8000/docs
echo ============================================================
