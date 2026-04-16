import uuid
import os

from app.services.job_fetcher import fetch_jobs
from app.services.job_service import job_exists,save_job
from app.rag.job_matcher import match_job

def cheap_filter(job):
    text = job["description"].lower()
    role_keywords = {
        "backend": ["java", "spring", "api", "microservices"],
        "frontend": ["react", "angular", "javascript"],
        "full stack": ["react", "node", "java", "api"],
        "genai": ["llm", "rag", "langchain", "ai"]
    }
    
    query = job.get("query","").lower()
    
    for role, keywords in role_keywords.items():
        if role in query:
            return any(k in text for k in keywords)
    
    return True


def run_pipeline():
    print("Runnign jOb Pipeline...")
    
    jobs= fetch_jobs()
    threshold = int(os.getenv("MATCH_THRESHOLD",85))
    
    for job in jobs:
        link = job["link"]
        
        if job_exists(link):
            print("Skipping duplicate:", link)
            continue
        
        if not cheap_filter(job):
            print("Skipping irrelevant:",link)
            continue
        
        result= match_job(job["description"])

        # ADD THIS: debug print
        print(f"Match result for {job['title']}: {result}")
        
        
        if not result:
            continue
        
        score = int(result.get("score",0))

          # ADD THIS: debug print
        print(f"Score for {job['title']}: {score} (threshold: {threshold})")
        
        if score >= threshold:
            save_job({
                "id": str(uuid.uuid4()),
                "title": job["title"],
                "company": job["company"],
                "description": job["description"],
                "link": link,
                "score": score,
                "matching_skills": result["matching_skills"],
                "missing_skills": result["missing_skills"],
                "summary": result["summary"],
                "query": job["query"]
            })
            
            print("Saved:", job["title"],score)