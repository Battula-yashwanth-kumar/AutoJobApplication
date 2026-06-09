import json
from app.orchestrator.state import OrchestratorState
from app.orchestrator.agent_registry import REGISTRY
from app.rag.model import get_llm

def planner_node(state: OrchestratorState) -> dict:
    llm = get_llm()
    prompt = f"""
You are a Master Orchestrator for a Job Application system.
Available agents:
{REGISTRY.get_descriptions()}
- general_chat: For greetings, small talk, or completely unrelated questions ONLY.

ROUTING RULES (follow strictly):
- Questions about the user's experience, skills, education, CTC, notice period,
  projects, profile, or resume → route to "resume_agent"
- Requests to find, search, or fetch jobs → route to "job_agent"
- Requests to send outreach, connect on LinkedIn, or message recruiters → route to "outreach_agent"
- Greetings or off-topic chat → route to "general_chat"

Conversation context: User said: "{state['user_message']}"

Return ONLY valid JSON:
{{
  "intent_summary": "one sentence",
  "plan": [
    {{"agent_id": "...", "task": "...", "description": "short label"}}
  ],
  "match_threshold": 80,
  "job_queries": [],
  "job_locations": []
}}
"""
    raw = llm.invoke(prompt)
    try:
        data = json.loads(raw.content.strip().replace("```json","").replace("```",""))
    except Exception:
        data = {
            "intent_summary": "Answering your question",
            "plan": [{"agent_id": "general_chat",
                      "task": state["user_message"],
                      "description": "Answering your question"}],
            "match_threshold": 80,
            "job_queries": [],
            "job_locations": []
        }
    return {
        "plan":            data["plan"],
        "intent_summary":  data.get("intent_summary", ""),
        "match_threshold": data.get("match_threshold", 80),
        "job_queries":     data.get("job_queries", []),
        "job_locations":   data.get("job_locations", []),
        "current_step":    0,
        "completed_steps": [],
        "jobs":            [],
        "matched_jobs":    [],
        "recruiter_leads": [],
        "response":        "",
        "error":           None
    }
