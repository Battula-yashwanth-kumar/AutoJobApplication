import json
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.a2a_agents.resume_agent.agent import handle_task

app=FastAPI()

with open("app/a2a_agents/resume_agent/agent_card.json") as f:
    AGENT_CARD= json.load(f)

@app.get("/.well-known/agent.json")
def get_agent_card():
    return JSONResponse(AGENT_CARD)

@app.post("/tasks/send")
async def receive_task(request: Request):
    body=await request.json()
    # Extract the message from A2A task format
    message = body.get("message",{}).get("parts",[{}])[0].get("text","")
    task_id=body.get("id","task-1")

    result=handle_task(message)

    return JSONResponse({
        "id":task_id,
        "status":"completed",
        "artifacts":[{
            "parts":[{
                "type":"text",
                "text":result
            }]
        }]
    })
    

if __name__ == "__main__":
    uvicorn.run(app,host="0.0.0.0",port=5003)

