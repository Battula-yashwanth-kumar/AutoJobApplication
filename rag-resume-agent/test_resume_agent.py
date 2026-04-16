"""
Quick test script to validate the Resume A2A Agent WITHOUT needing the Job Agent.
Run the Resume A2A Agent first:
    python -m app.a2a_agents.resume_agent.server

Then run this script:
    python test_resume_agent.py
"""

import httpx
import json

RESUME_AGENT_URL = "http://localhost:5003"

def send_a2a_task(message: str) -> dict:
    response = httpx.post(
        f"{RESUME_AGENT_URL}/tasks/send",
        json={
            "id": "test-task-1",
            "message": {
                "role": "user",
                "parts": [{"type": "text", "text": message}]
            }
        },
        timeout=60.0  # LLM calls can take time
    )
    return response.json()

if __name__ == "__main__":
    print("=" * 50)
    print("TEST 1: Get Resume Context")
    print("=" * 50)
    result = send_a2a_task("skills experience projects")
    print(result["artifacts"][0]["parts"][0]["text"][:500])  # print first 500 chars

    print("\n" + "=" * 50)
    print("TEST 2: Match Job with Resume")
    print("=" * 50)
    sample_jd = """
    Match this job:
    Backend Engineer at Google.
    Requirements: Python, FastAPI, REST APIs, microservices, cloud platforms (GCP/AWS).
    Experience: 2+ years in backend development.
    """
    result = send_a2a_task(sample_jd)
    print(result["artifacts"][0]["parts"][0]["text"])
