import json
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from .agent import handle_task

app = FastAPI(title="LinkedIn Outreach A2A Agent")

print("[OutreachAgent] A2A server ready on :5004")

# Discovery
@app.get("/.well-known/agent.json")
def get_card():
    with open("app/a2a_agents/outreach_agent/agent_card.json") as f:
        return json.load(f)

# Execution
@app.post("/tasks/send")
async def receive_task(request: Request):
    body = await request.json()
    message = body.get("message", {}).get("parts", [{}])[0].get("text", "")
    task_id = body.get("id", "outreach-1")
    
    print(f"[OutreachAgent] Task received → {message[:120]}")
    result = await handle_task(message)
    print(f"[OutreachAgent] Task result  → {result[:120]}")

    return JSONResponse({
        "id": task_id,
        "status": "completed",
        "artifacts": [{"parts": [{"type": "text", "text": result}]}]
    })

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=5004)
