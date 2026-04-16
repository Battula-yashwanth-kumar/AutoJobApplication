import httpx
import json
import uuid
import os
from typing import TypedDict,List, Dict
from langgraph.graph import StateGraph, END
from app.rag.model import get_llm
from app.config import init_vertex

init_vertex()

# Production Configuration: Just the seed URLs where agents live
SEED_URLS = os.getenv("AGENT_SEEDS", "http://localhost:5002,http://localhost:5003").split(",")

class AgentRegistry:
    def __init__(self, seeds: List[str]):
        self.seeds = seeds
        self.agents: Dict[str, dict] = {}

    def discover(self):
        """Standard A2A Network Discovery: Handshake with agents to learn their identity."""
        print(f"[Orchestrator] Discovering agents from seeds: {self.seeds}")
        for url in self.seeds:
            url = url.strip()
            if not url: continue
            try:
                resp = httpx.get(f"{url}/.well-known/agent.json", timeout=5.0)
                if resp.status_code == 200:
                    card = resp.json()
                    card_url = card.get("url", url)
                    self.agents[card["id"]] = {**card, "url": card_url}
                    print(f"[Orchestrator] Registered: {card['name']} ({card['id']})")
                else:
                    print(f"[Orchestrator] Agent at {url} returned status {resp.status_code}")
            except Exception as e:
                print(f"[Orchestrator] Agent at {url} is offline: {e}")

    def get_descriptions(self) -> str:
        """Inject agent descriptions into LLM prompt."""
        return "\n".join([f"- {aid}: {c['description']}" for aid, c in self.agents.items()])

# Initial discovery on startup
REGISTRY = AgentRegistry(SEED_URLS)
REGISTRY.discover()

class OrchestratorState(TypedDict):
    user_message: str
    plan: List[Dict[str, str]]  # List of {"agent_id": "...", "task": "..."}
    current_step: int
    match_threshold: int
    job_queries: List[str]
    job_locations: List[str]
    jobs: List[dict]
    matched_jobs: List[dict]
    response: str

def send_a2a_task(agent_url: str, message: str) -> str:
    """Standard A2A task delivery."""
    task_id = str(uuid.uuid4())
    try:
        response = httpx.post(
            f"{agent_url}/tasks/send",
            json={
                "id": task_id,
                "message": {"role": "user", "parts": [{"type": "text", "text": message}]}
            },
            timeout=999.0
        )
        if response.status_code != 200:
            return json.dumps({"error": f"Agent error: {response.text[:100]}"})
        data = response.json()
        return data["artifacts"][0]["parts"][0]["text"]
    except Exception as e:
        return json.dumps({"error": f"Connection to agent failed: {e}"})

# ─── Node 1: Planner ──────────────────────────────────────────────────────────
def planner_node(state: OrchestratorState):
    """Use LLM to generate a sequence of agent calls (The Plan)."""
    llm = get_llm()
    agent_desc = REGISTRY.get_descriptions()
    
    prompt = f"""
You are the Master Orchestrator for a Job Application system.
Agents available:
{agent_desc}
- general_chat: Use for greetings or when no other agent fits.
User Message: "{state['user_message']}"
OBJECTIVE:
Create a multi-step JSON plan. Solve complex requests in order:
1. If the user provides resume text, your FIRST step MUST be 'resume-analyst-agent' to update the DB.
2. If the user wants jobs, your NEXT step MUST be 'job-finder-agent'.
3. If the user wants to "match" or "find relevant" jobs, your FINAL step MUST be 'resume-analyst-agent' with the task "Match these jobs against my resume".
Return ONLY a JSON object:
{{
  "plan": [
    {{
      "agent_id": "agent-id-here",
      "task": "Specific instruction for this agent"
    }}
  ],
  "match_threshold": (Extract the percentage score the user requested, e.g. 90. If not mentioned, use 80),
  "job_queries": ["Software Engineer"],
  "job_locations": ["Hyderabad"]
}}
Note: When chaining 'job-finder-agent' and 'resume-analyst-agent', the Match step will automatically receive the list of jobs found in the previous step.
"""
    resp = llm.invoke(prompt)
    try:
        content = resp.content.strip().replace("```json", "").replace("```", "")
        data = json.loads(content)
        return {
            "plan": data.get("plan", [{"agent_id": "general_chat", "task": state["user_message"]}]),
            "match_threshold": data.get("match_threshold", 80),
            "job_queries": data.get("job_queries", []),
            "job_locations": data.get("job_locations", []),
            "current_step": 0,
            "jobs": [],
            "matched_jobs": []
        }
    except:
        return {"plan": [{"agent_id": "general_chat", "task": state["user_message"]}], "current_step": 0}

# ─── Node 2: Agent Execution Loop ─────────────────────────────────────────────
def execute_agent_node(state: OrchestratorState):
    plan = state.get("plan", [])
    step_idx = state.get("current_step", 0)
    
    if step_idx >= len(plan):
        return {"response": state.get("response", "Task completed.")}

    current_task = plan[step_idx]
    agent_id = current_task["agent_id"]
    
    if agent_id == "general_chat":
        llm = get_llm()
        resp = llm.invoke(current_task["task"])
        return {"response": resp.content, "current_step": step_idx + 1}

    agent_card = REGISTRY.agents.get(agent_id)
    if not agent_card:
        return {"response": f"Agent {agent_id} not found.", "current_step": step_idx + 1}

    # Pass existing context (like found jobs) to the next agent
    context = {
        "msg": current_task["task"],
        "queries": state.get("job_queries", []),
        "locations": state.get("job_locations", []),
        "match_threshold": state.get("match_threshold", 80),
        "found_jobs": state.get("jobs", [])
    }
    
    # Robust JSON parsing for agent results
    def safe_json_parse(text: str):
        try:
            val = json.loads(text)
            if isinstance(val, str): # Handle double-encoded JSON
                return json.loads(val)
            return val
        except:
            return text

    raw_result = send_a2a_task(agent_card["url"], json.dumps(context))
    result = safe_json_parse(raw_result)
    
    new_data = {}
    if isinstance(result, list):
        if result and isinstance(result[0], dict) and "score" in result[0]:
            new_data["matched_jobs"] = result
            new_data["response"] = f"Step {step_idx+1}: Scored {len(result)} jobs."
        else:
            new_data["jobs"] = result
            new_data["response"] = f"Step {step_idx+1}: Found {len(result)} jobs."
    else:
        new_data["response"] = str(result)

    new_data["current_step"] = step_idx + 1
    return new_data

# ─── Graph Building ──────────────────────────────────────────────────────────
def build_orchestrator():
    builder = StateGraph(OrchestratorState)
    builder.add_node("planner", planner_node)
    builder.add_node("execute_agent", execute_agent_node)
    
    builder.set_entry_point("planner")
    
    def decider(state):
        if state["current_step"] < len(state["plan"]):
            return "execute_agent"
        return END

    builder.add_edge("planner", "execute_agent")
    builder.add_conditional_edges("execute_agent", decider)
    
    return builder.compile()

if __name__ == "__main__":
    orchestrator = build_orchestrator()
    print("Sequential Orchestrator ready with agents:", list(REGISTRY.agents.keys()))
    








# import httpx
# import json
# import uuid
# from langgraph.graph import StateGraph, END
# from typing import TypedDict, List
# from app.rag.model import get_llm
# from app.config import init_vertex

# init_vertex()

# RESUME_AGENT_URL = "http://localhost:5003"
# JOB_AGENT_URL    = "http://localhost:5002"


# class OrchestratorState(TypedDict):
#     user_message: str
#     intent: str
#     job_queries: List[str]
#     job_locations: List[str]
#     match_threshold: int
#     jobs: List[dict]
#     matched_jobs: List[dict]
#     response: str


# def send_a2a_task(agent_url: str, message: str) -> str:
#     """Send a task to an A2A agent and return the result text."""
#     task_id=str(uuid.uuid4())
#     response = httpx.post(
#         f"{agent_url}/tasks/send",
#         json={
#             "id": task_id,
#             "message": {
#                 "role": "user",
#                 "parts": [{"type": "text", "text": message}]
#             }
#         },
#         timeout=999.0
#     )
#     if response.status_code !=200:
#         return json.dumps({"error":f"Agent returned status code {response.status_code}:{response.text[:100]}"})
#     data = response.json()
#     return data["artifacts"][0]["parts"][0]["text"]


# # ─── Node 1: Router ───────────────────────────────────────────────────────────
# def route(state: OrchestratorState):
#     """Extract intent and parameters from user message using LLM."""
#     llm = get_llm()
#     prompt =f"""
# You are an intelligent orchestrator for a job application assistant.
# User message: "{state['user_message']}"
# Analyze the message and return a JSON object:
# - "intent": One of (find_jobs, list_saved_jobs, match_jobs, find_and_match, upload_resume, delete_resume, query_resume, general_chat)
# - "match_threshold": Integer (0-100) if specified (e.g. "90%"), else 80.
# - "job_queries": List of job titles extracted.
# - "job_locations": List of locations extracted.
# Return ONLY JSON.
# """
#     response = llm.invoke(prompt)
#     try:
#         content=response.content.strip().replace("```json","").replace("```","")
#         data= json.loads(content)
#         return {
#             "intent": data.get("intent","general_chat"),
#             "match_threshold":data.get("match_threshold",80),
#             "job_queries": data.get("job_queries",[]),
#             "job_locations": data.get("job_locations",[])
#         }
#     except:
#         return {"intent": "general_chat","match_threshold":80,"job_queries":[],"job_locations":[]}



# # ─── Node 2: Find Jobs ────────────────────────────────────────────────────────
# def find_jobs(state: OrchestratorState):
#     task_msg = json.dumps({
#         "queries":state.get("job_queries",[]),
#         "locations":state.get("job_locations",[])
#     })
#     result = send_a2a_task(JOB_AGENT_URL, f"Search params: {task_msg}")
#     print(f"[find_jobs] raw result from job agent: {repr(result)}")
#     try:
#         jobs = json.loads(result) 
#         # Guard against double-encoded string
#         if isinstance(jobs, str):
#             jobs = json.loads(jobs)
#         if not isinstance(jobs, list):
#             jobs = []
#     except json.JSONDecodeError as e:
#         print(f"[find_jobs] JSON parse failed: {e}")
#         jobs = []
#     return {
#         "jobs": jobs,
#         "response": f"Found {len(jobs)} job(s) for you."
#     }


# def list_saved_jobs(state:OrchestratorState):
#     """ Ask Job Agent to fetch jobs from the database (not search)."""
#     result = send_a2a_task(JOB_AGENT_URL,"List all saved jobs from database")
#     try:
#         jobs = json.loads(result)
#         if isinstance(jobs, str):
#             jobs = json.loads(jobs)
#             return {"jobs":jobs,"response":f"Found {len(jobs)} saved jobs."}
#     except:
#         return {"jobs":[],"response":"No saved jobs found."}


# # ─── Node 3: Match Jobs ───────────────────────────────────────────────────────
# def match_jobs(state: OrchestratorState):
#     """Ask Resume Analyst Agent to score each job against the resume."""
#     matched = []
#     threshold = state.get("match_threshold",85)
#     for job in state["jobs"]:
#         result = send_a2a_task(RESUME_AGENT_URL, f"Match this job:\n{job['description']}")
#         score_data = json.loads(result)
#         if score_data.get("score", 0) >= threshold:
#             matched.append({**job, **score_data})
#     msg = f"Found {len(matched)} matches with score >= {threshold}%."
#     return {"matched_jobs": matched,"response":msg}

# # general chat
# def general_chat(state: OrchestratorState):
#     llm = get_llm()
#     response = llm.invoke(state["user_message"])
#     return {"response" : response.content}

# # ─── Node 4: Upload Resume ────────────────────────────────────────────────────
# def upload_resume(state: OrchestratorState):
#     """Ask Resume Agent to ingest/update the resume."""
#     result = send_a2a_task(RESUME_AGENT_URL, state["user_message"])
#     print(f"[Orchestrator] Resume upload result: {result}")
#     return {"matched_jobs": []}


# # ─── Router Decision Function ─────────────────────────────────────────────────
# def decide_next_node(state: OrchestratorState) -> str:
#     """Conditional edge: based on intent, decide which node to run next."""
#     intent = state.get("intent", "")
#     if intent == "find_jobs":
#         return "find_jobs"
#     elif intent == "match_jobs":
#         return "match_jobs"
#     elif intent == "find_and_match":
#         return "find_jobs"       # find first, then match_jobs follows via edge
#     elif intent == "upload_resume":
#         return "upload_resume"
#     elif intent == "list_saved_jobs":
#         return "list_saved_jobs"
#     else:
#         # Unknown intent — default to match_jobs
#         print(f"[Orchestrator] Unknown intent '{intent}', defaulting to general_chat")
#         return "general_chat"


# # ─── Build the Graph ──────────────────────────────────────────────────────────
# def build_orchestrator():
#     graph = StateGraph(OrchestratorState)

#     # Add all nodes
#     graph.add_node("route",         route)
#     graph.add_node("find_jobs",     find_jobs)
#     graph.add_node("match_jobs",    match_jobs)
#     graph.add_node("upload_resume", upload_resume)
#     graph.add_node("general_chat",general_chat)
#     graph.add_node("list_saved_jobs",list_saved_jobs)

#     # Entry point is always the router
#     graph.set_entry_point("route")

#     # Conditional edge from router → appropriate node
#     graph.add_conditional_edges("route", decide_next_node, {
#         "find_jobs":      "find_jobs",
#         "match_jobs":     "match_jobs",
#         "find_and_match": "find_jobs",
#         "upload_resume":  "upload_resume",
#         "general_chat":   "general_chat",
#         "list_saved_jobs":"list_saved_jobs"
#     })

#     # After find_jobs, always go to match_jobs (for find_and_match flow)
#     graph.add_edge("find_jobs",     "match_jobs")
#     graph.add_edge("match_jobs",    END)
#     graph.add_edge("upload_resume", END)
#     graph.add_edge("general_chat",  END)
#     graph.add_edge("list_saved_jobs",END)

#     return graph.compile()


# # ─── Run ──────────────────────────────────────────────────────────────────────
# if __name__ == "__main__":
#     orchestrator = build_orchestrator()

#     # Simulate a user message — change this to test different intents
#     user_message = "Match this job with my resume: Python backend developer with FastAPI, Docker, PostgreSQL"

#     result = orchestrator.invoke({
#         "user_message": user_message,
#         "intent": "",
#         "jobs": [],
#         "matched_jobs": []
#     })

#     print("\n===== RESULT =====")
#     print("Intent detected:", result.get("intent"))
#     print("Matched jobs:", result.get("matched_jobs"))