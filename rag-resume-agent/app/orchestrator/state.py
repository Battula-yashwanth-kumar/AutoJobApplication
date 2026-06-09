from typing import Dict, TypedDict, List, Optional

class PlanStep(TypedDict):
    agent_id: str
    task: str
    description: str
    
class OrchestratorState(TypedDict):
    user_message: str
    plan: List[PlanStep]
    intent_summary: str
    job_queries: List[str]
    job_locations: List[str]
    match_threshold: int
    current_step: int
    completed_steps: List[Dict]
    jobs: List[Dict]
    matched_jobs: List[Dict]
    recruiter_leads: List[dict]
    response: str
    error: Optional[str]