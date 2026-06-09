@echo off
cd C:\Users\YashwanthKumarBattul\Personal\RAG\rag-resume-agent

echo ============================================================
echo   RAG Job Agent - Starting All Services
echo ============================================================

:: ── 1. MCP Servers (Tool Layer) ──────────────────────────────
echo [1/5] Starting MCP Servers...
start "Job MCP     :6002" cmd /k "venv\Scripts\activate && python -m app.mcp_servers.job_server"
start "Resume MCP  :6003" cmd /k "venv\Scripts\activate && python -m app.mcp_servers.resume_server"
start "Outreach MCP:6004" cmd /k "venv\Scripts\activate && python -m app.mcp_servers.outreach_server"
timeout /t 5 /nobreak > nul

:: ── 2. A2A Agents (Logic Layer) ──────────────────────────────
echo [2/5] Starting A2A Agents...
start "Job Agent     :5002" cmd /k "venv\Scripts\activate && python -m app.a2a_agents.job_agent.server"
start "Resume Agent  :5003" cmd /k "venv\Scripts\activate && python -m app.a2a_agents.resume_agent.server"
start "Outreach Agent:5004" cmd /k "venv\Scripts\activate && python -m app.a2a_agents.outreach_agent.server"
:: Wait for all agents to be fully online before orchestrator discovery
timeout /t 10 /nobreak > nul

:: ── 3. FastAPI Orchestrator ───────────────────────────────────
echo [3/5] Starting FastAPI Orchestrator...
start "FastAPI :8000" cmd /k "venv\Scripts\activate && uvicorn app.main:app --reload --port 8000"
timeout /t 5 /nobreak > nul

:: ── 4. React Frontend ─────────────────────────────────────────
echo [4/5] Starting React Frontend...
start "React UI :5173" cmd /k "cd C:\Users\YashwanthKumarBattul\Personal\RAG\Web && npm run dev"

:: ── 5. LinkedIn Worker (manual trigger) ──────────────────────
:: NOTE: The worker also runs automatically every 30 min via APScheduler.
:: Use this only to trigger it manually on demand.
echo [5/5] LinkedIn Worker is scheduled (every 30 min via APScheduler).
echo       To run it manually: python -m app.workers.linkedin_worker

echo.
echo ============================================================
echo   All services starting. Wait ~15 seconds for full boot.
echo ============================================================
echo.
echo   MCP Servers    : :6002  :6003  :6004
echo   A2A Agents     : :5002  :5003  :5004
echo   FastAPI API    : http://127.0.0.1:8000
echo   React UI       : http://localhost:5173
echo   API Docs       : http://127.0.0.1:8000/docs
echo.
echo   LinkedIn Worker: runs every 30 min (APScheduler)
echo                    manual: python -m app.workers.linkedin_worker
echo ============================================================
