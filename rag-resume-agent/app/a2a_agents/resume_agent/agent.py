import json
from app.config import init_vertex
from app.rag.model import get_llm
from app.rag.retriever import hybrid_retriever
from app.rag.job_matcher import match_job
from app.rag.ingest import ingest_documents
from app.utils.parser import load_resume
from app.services.job_service import save_job,job_exists

init_vertex()

def handle_task(task_message: str) -> str:
    """
    Truly LLM-driven task handler for Resume Analysis.
    Discards keywords for a structured LLM decision process.
    """
    llm = get_llm()

    # Extract the human-readable message for intent classification.
    # The orchestrator sends a JSON context blob; we only want the 'msg' field
    # so the LLM doesn't see found_jobs/match_threshold and misclassify as match.
    try:
        _ctx = json.loads(task_message)
        intent_message = _ctx.get("msg", task_message)
    except Exception:
        intent_message = task_message

    # Analyze the request
    prompt = f"""
You are a Resume Analyst. Below is a task request.
Request: {intent_message}

Your capabilities:
1. "match": Match job description(s) against the resume.
2. "update": Update the resume database with new info or PDF path.
3. "query": Answer questions about the user's resume (skills, experience).

Return ONLY a JSON object:
{{
  "intent": "match" | "update" | "query",
  "data": "The relevant content extracted from the request (JD, Path, or Question)"
}}
"""
    # 1. Ask the LLM to decide
    response = llm.invoke(prompt)
    try:
        content = response.content.strip().replace("```json", "").replace("```", "")
        decision = json.loads(content)
        intent = decision.get("intent", "query")
        extracted_data = decision.get("data", intent_message)
        if not isinstance(extracted_data, str):
            extracted_data = json.dumps(extracted_data)
    except Exception:
        # Fallback if LLM fails JSON
        intent = "query"
        extracted_data = intent_message

    # 2. Process the original context if it's JSON (for found_jobs etc.)
    try:
        original_data = json.loads(task_message)
    except:
        original_data = {}

    # 3. Execute based on LLM Intent
    if intent == "match":
        jobs_to_match = original_data.get("found_jobs", [])
        threshold = original_data.get("match_threshold", 80) # Extract threshold
        
        if jobs_to_match and isinstance(jobs_to_match, list):
            results = []
            for job in jobs_to_match:
                match_res = match_job(job.get("description", ""))
                if match_res and match_res.get("score", 0) >= threshold:
                    full_job={**job,**match_res}
                    results.append(full_job)
                    if "link" in full_job and not job_exists(full_job.get("link")):
                        try:
                            save_job(full_job)
                        except Exception as e:
                            print(f"Error saving job:{e}")
            return json.dumps(results)
        
        # Single JD matching
        result = match_job(extracted_data)
        return json.dumps(result) if result else json.dumps({"score": 0, "error": "Match failed"})

    elif intent == "update":
        if "temp/" in extracted_data or "C:" in extracted_data:
            path = extracted_data.split(":")[-1].strip() if ":" in extracted_data else extracted_data
            try:
                docs = load_resume(path)
                ingest_documents(docs)
                return json.dumps({"status": "success", "message": f"Resume updated from {path}"})
            except Exception as e:
                return json.dumps({"status": "error", "message": str(e)})
        else:
            from langchain_core.documents import Document
            ingest_documents([Document(page_content=extracted_data, metadata={"source": "direct_input"})])
            return json.dumps({"status": "success", "message": "Resume database updated with provided text."})

    else:
        # Default: query — fetch RAG context then ask LLM to synthesize a real answer
        from datetime import date

        # Run multiple targeted queries and merge so all experience entries are captured
        seen: set[str] = set()
        chunks: list[str] = []
        for q in [extracted_data, "work experience internship job title dates", "current company role duration"]:
            try:
                chunk = hybrid_retriever(q)
                if chunk and chunk not in seen:
                    seen.add(chunk)
                    chunks.append(chunk)
            except Exception:
                pass
        rag_context = "\n\n---\n\n".join(chunks)

        answer_prompt = f"""You are a resume analyst assistant. Today's date is {date.today().strftime('%B %Y')}.

The following is the user's profile / resume content retrieved from the knowledge base:
---
{rag_context}
---

Question: {extracted_data}

Instructions:
- List EVERY work experience entry found in the profile with its start and end date.
- For any role with end date "Present", use today's date ({date.today().strftime('%B %Y')}) as the end date.
- Calculate the exact duration of each role in years and months.
- Sum ALL roles (including internships) → "Total including internships: X years Y months"
- Sum only full-time / non-intern roles → "Total excluding internships: X years Y months"
- Show the breakdown clearly so the user can verify each calculation.
- Use only data from the profile above — do not guess or assume."""

        answer = llm.invoke(answer_prompt)
        return answer.content
