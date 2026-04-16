<!-- Stop & remove existing containers + rebuild from scratch 
-->

docker-compose down
docker-compose up --build -d

<!-- If containers already exist and you just want to restart -->
docker-compose up -d


<!-- If you want to run app locally (not in Docker) but connect to the DB container -->

docker-compose up -d postgres

uvicorn app.main:app --reload --port 8000


# View running containers
docker ps

# View app logs
docker logs rag_app -f

# View postgres logs
docker logs postgres_db -f

# Rebuild only the app (not postgres)
docker-compose up --build -d app

# Stop everything
docker-compose down

# Stop everything and also remove the postgres data volume
docker-compose down -v


# Terminal 1 — Resume MCP Server
python -m app.mcp_servers.resume_server

# Terminal 2 — Job MCP Server  
python -m app.mcp_servers.job_server

# Terminal 3 — Resume A2A Agent
python app/a2a_agents/resume_agent/server.py

# Terminal 4 — Job A2A Agent (you'll build this similarly)
python app/a2a_agents/job_agent/server.py

# Terminal 5 — Orchestrator
python app/orchestrator/orchestrator.py
# Terminal 1 — Resume MCP Server
python -m app.mcp_servers.resume_server

# Terminal 2 — Job MCP Server  
python -m app.mcp_servers.job_server

# Terminal 3 — Resume A2A Agent
python app/a2a_agents/resume_agent/server.py

# Terminal 4 — Job A2A Agent (you'll build this similarly)
python app/a2a_agents/job_agent/server.py

# Terminal 5 — Orchestrator
python app/orchestrator/orchestrator.py
