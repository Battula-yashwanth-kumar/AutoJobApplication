import requests
import json

URL = "http://127.0.0.1:8000/chat"

# 1. Define your resume content
# The resume text can have any number of newlines, quotes, or special characters.
resume_text = """
Yashwanth Kumar Battula
...
Information Technology
...
Skills: Java, Python, Javascript, React.js, Spring Boot, PostgreSQL, Docker
...
"""

# 2. Define your instructions and preferences
# This multi-step instruction will be parsed by the Orchestrator's Sequential Planner.
user_instruction = f"""
Here is my current resume:
{resume_text}

1. Update my resume in the database.
2. Find all relevant Software Developer or Full Stack Developer jobs in Hyderabad or Remote.
3. Match them against my resume and display jobs with >90% match score.
"""

# 3. Create the payload
payload = {
    "message": user_instruction
}

# 4. Fire the request
print(f"Sending request to {URL}...")
try:
    response = requests.post(URL, json=payload, timeout=120.0)
    
    if response.status_code == 200:
        result = response.json()
        print("\n=== RESPONSE ===")
        print(f"Message: {result.get('message')}")
        print(f"Steps Executed: {result.get('steps_executed')}")
        print("\n--- The AI's Plan ---")
        for i, step in enumerate(result.get("plan", [])):
            print(f"  {i+1}. Agent [{step['agent_id']}]: {step['task']}")
            
        print("\n--- Matched Jobs ---")
        for match in result.get("matched_jobs", []):
            print(f"- {match.get('title')} at {match.get('company')} (Score: {match.get('score')}%)")
            
    else:
        print(f"Error {response.status_code}: {response.text}")

except Exception as e:
    print(f"Connection failed: {e}")
