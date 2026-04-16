@echo off
cd C:\Users\YashwanthKumarBattul\Personal\RAG\rag-resume-agent

:: 1. Start MCP Servers (Tool Layer)
start "Job MCP" cmd /k "venv\Scripts\activate && python -m app.mcp_servers.job_server"
start "Resume MCP" cmd /k "venv\Scripts\activate && python -m app.mcp_servers.resume_server"
timeout /t 5 /nobreak

:: 2. Start A2A Agents (Logic Layer)
start "Job Agent" cmd /k "venv\Scripts\activate && python -m app.a2a_agents.job_agent.server"
start "Resume Agent" cmd /k "venv\Scripts\activate && python -m app.a2a_agents.resume_agent.server"
:: Wait 10 seconds to ensure agents are fully online before Orchestrator discovery
timeout /t 10 /nobreak

:: 3. Start Main App (Orchestrator Backend)
start "FastAPI App" cmd /k "venv\Scripts\activate && uvicorn app.main:app --reload --port 8000"

:: 4. Start React Frontend
start "React UI" cmd /k "cd C:\Users\YashwanthKumarBattul\Personal\RAG\Web && npm run dev"

echo All services are starting...
echo Backend API: http://127.0.0.1:8000
echo User Interface will pop up in your browser!
