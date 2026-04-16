import json
from app.rag.retriever import hybrid_retriever
from app.rag.model import get_llm

def get_resume_context():
    content = hybrid_retriever("skills experience projects")
    
    return content

def match_job(jd):
    resume_context=get_resume_context()
    llm = get_llm()
    
    prompt = f"""
    You are an AI recruiter.
    
    Compare resume with job description.
    
    Resume: {resume_context}
    
    Job: {jd}
    
    Return ONLY JSON:
    {{
        "score": number,
        "matching_skills": [],
        "missing_skills": [],
        "summary": ""
    }}
    
    
    
    """
    
    res = llm.invoke(prompt)
    
    try:
        text = res.content.strip()
        if text.startswith("```"):
            text=text.split("\n",1)[1]
            text = text.rsplit("```",1)[0]
            return json.loads(text.strip())
    except Exception as e:
        print(f"Failed to parse LLM response: {e}")
        print(f"Raw response: {res.content}")
        return None