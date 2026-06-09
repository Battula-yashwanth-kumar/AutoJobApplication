import json, asyncio
from typing import AsyncGenerator
from app.orchestrator.state import OrchestratorState
from app.orchestrator.graph import GRAPH

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"

async def stream_orchestrator(user_message: str) -> AsyncGenerator[str, None]:
    initial: OrchestratorState = {
        "user_message":    user_message,
        "plan":            [],
        "intent_summary":  "",
        "job_queries":     [],
        "job_locations":   [],
        "match_threshold": 80,
        "current_step":    0,
        "completed_steps": [],
        "jobs":            [],
        "matched_jobs":    [],
        "recruiter_leads": [],
        "response":        "",
        "error":           None
    }

    yield _sse("thinking", {"text": "Planning your request..."})

    full_state = dict(initial)
    seen_steps = set()

    try:
        async for update in GRAPH.astream(initial, stream_mode="updates"):  # ← astream not stream
            node_name   = list(update.keys())[0]
            node_output = update[node_name]
            full_state.update(node_output)

            if node_name == "planner":
                plan = node_output.get("plan", [])
                yield _sse("plan_ready", {
                    "intent_summary": node_output.get("intent_summary", ""),
                    "total_steps":    len(plan),
                    "steps": [
                        {"index": i, "agent_id": s["agent_id"],
                         "description": s["description"], "status": "pending"}
                        for i, s in enumerate(plan)
                    ]
                })

            elif node_name == "execute":
                completed = node_output.get("completed_steps", [])
                for step in completed:
                    if step["index"] not in seen_steps:
                        seen_steps.add(step["index"])
                        yield _sse("step_done", step)
                        await asyncio.sleep(0.05)

                response = node_output.get("response", "")
                if response:
                    for word in response.split():
                        yield _sse("token", {"text": word + " "})
                        await asyncio.sleep(0.035)

    except Exception as e:
        # Errors surface as SSE events instead of silent stream crashes
        yield _sse("error", {"message": str(e)})
        return

    yield _sse("done", {
        "response":        full_state.get("response", ""),
        "matched_jobs":    full_state.get("matched_jobs", []),
        "recruiter_leads": full_state.get("recruiter_leads", []),
        "jobs_count":      len(full_state.get("jobs", []))
    })
