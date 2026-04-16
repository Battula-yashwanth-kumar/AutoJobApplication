import json
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.a2a_agents.job_agent.agent import handle_task

app = FastAPI(title="Job Finder A2A Agent")

# Load the agent's identity and skills
with open("app/a2a_agents/job_agent/agent_card.json") as f:
    AGENT_CARD = json.load(f)

@app.get("/.well-known/agent.json")
def get_agent_card():
    """Discovery endpoint for the A2A protocol."""
    return JSONResponse(AGENT_CARD)

@app.post("/tasks/send")
async def receive_task(request: Request):
    """Execution endpoint for the A2A protocol."""
    body = await request.json()
    
    # Extract the user message from the A2A message format
    # Format: {"message": {"parts": [{"text": "..."}]}}
    message = body.get("message", {}).get("parts", [{}])[0].get("text", "")
    task_id = body.get("id", "task-1")
    
    # Route to the agent logic
    result = await handle_task(message)
    
    # Return response in A2A format
    return JSONResponse({
        "id": task_id,
        "status": {"state": "completed"},
        "artifacts": [{
            "parts": [{"type": "text", "text": result}]
        }]
    })

if __name__ == "__main__":
    # Runs on port 5002 as defined in the agent_card.json
    uvicorn.run(app, host="0.0.0.0", port=5002)
