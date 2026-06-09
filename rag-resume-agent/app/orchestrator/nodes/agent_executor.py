import json, uuid, httpx
from app.orchestrator.state import OrchestratorState
from app.orchestrator.agent_registry import REGISTRY
from app.rag.model import get_llm

def _send_a2a(agent_url: str, message: str) -> str:
    task_id = str(uuid.uuid4())
    r = httpx.post(f"{agent_url}/tasks/send", json={
        "id": task_id,
        "message": {"role": "user", "parts": [{"type": "text", "text": message}]}
    }, timeout=999.0)
    if r.status_code != 200:
        return json.dumps({"error": r.text[:200]})
    return r.json()["artifacts"][0]["parts"][0]["text"]

def _parse(raw:str) :
    try: 
        val = json.loads(raw)
        return json.dumps(val) if isinstance(val, dict) else val
    except Exception:
        return raw
    
def _apply_result(result,state:dict)-> dict:
    """
    Each agent declare what it returns.
    New agents  = new handler here. Orchestrator loop never changes.

    Args:
        result (_type_): _description_
        state (dict): _description_

    Returns:
        dict: _description_
    """
    
    if not isinstance(result,list):
        return {"response": result}
    
    if result and "score" in result[0]:
        return {"matched_jobs": result}
    
    if result and "profile_url" in result[0]:
        return {"recruiter_leads": result}
    
    return {"jobs": result}

def agent_executor_node(state: OrchestratorState) -> dict:
    idx = state["current_step"]
    plan = state["plan"]
    step = plan[idx]
    agent_id = step["agent_id"]
    
    if agent_id == "general_chat":
        llm = get_llm()

        # Always pull RAG context so questions about "my experience / skills / profile"
        # are answered from the actual uploaded document, not hallucinated.
        from app.rag.retriever import hybrid_retriever
        from datetime import date
        try:
            rag_context = hybrid_retriever(step["task"])
        except Exception:
            rag_context = ""

        prompt = (
            f"You are a helpful job-hunting assistant. Today's date is {date.today().strftime('%B %Y')}.\n\n"
            f"The following is extracted from the user's personal profile / resume stored in the RAG knowledge base:\n"
            f"---\n{rag_context}\n---\n\n"
            f"User question: {step['task']}\n\n"
            f"Answer the question accurately using only the profile context above. "
            f"If you need to calculate dates or durations, use today's date for any role marked 'Present'. "
            f"Be concise and direct."
        )
        resp = llm.invoke(prompt)

        return {
            "response": resp.content,
            "current_step": idx+1,
            "completed_steps": state["completed_steps"] + [{
                "index": idx,
                "agent_id": agent_id,
                "description": step["description"],
                "status": "done",
                "achievement": "Response generated"
            }]
        }
    
    agent_card = REGISTRY.agents.get(agent_id)
    if not agent_card:
        return {
            "current_step": idx+1,
            "completed_steps": state["completed_steps"] +[{
                "index": idx,
                "agent_id": agent_id,
                "description": step["description"],
                "status": "skipped",
                "achievement": f"Agent {agent_id} offline"
            }]
        }
    
    context = {
        "msg":             step["task"],
        "queries":         state.get("job_queries", []),
        "locations":       state.get("job_locations", []),
        "match_threshold": state.get("match_threshold", 80),
        "found_jobs":      state.get("jobs", []),
        "matched_jobs":    state.get("matched_jobs", []),
    }
    
    try:
        raw = _send_a2a(agent_card["url"], json.dumps(context))
        result = _parse(raw)
        update = _apply_result(result, state)
        count = len(result) if isinstance(result, list) else None

        # Parse structured response for outreach agent achievement text
        _resp_data = {}
        if isinstance(result, str):
            try:
                _resp_data = json.loads(result)
            except Exception:
                pass

        if "matched_jobs" in update:
            achievement = f"Matched {count} jobs"
        elif "jobs" in update:
            achievement = f"Found {count} jobs"
        elif "recruiter_leads" in update:
            achievement = f"Found {count} leads"
        elif _resp_data.get("status") == "queued":
            n = _resp_data.get("tasks_created", 0)
            achievement = f"Queued outreach for {n // 2} companies"
        else:
            achievement = "Step completed"
        return{
            **update,
            "current_step":idx+1,
            "completed_steps": state["completed_steps"] +[{
                "index": idx,
                "agent_id": agent_id,
                "description": step["description"],
                "status": "done",
                "achievement": achievement,
                "count": count
            }]
        }
        
    except Exception as e:
        return {
            "current_step": idx+1,
            "completed_steps": state["completed_steps"] + [{
                "index" : idx,
                "agent_id": agent_id,
                "description": step["description"],
                "status":"error",
                "achievement": str(e)[:80]
            }]
        }