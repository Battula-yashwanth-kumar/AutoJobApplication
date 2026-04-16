from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import os, shutil
from app.config import init_vertex
from app.utils.parser import load_resume
from app.rag.ingest import ingest_documents,delete_resume
from app.rag.agent import build_graph
from app.scheduler import start_scheduler
from app.services.job_pipeline import run_pipeline
from app.db import get_connection
from app.orchestrator.orchestrator import build_orchestrator


init_vertex()
app = FastAPI(title="Job Application Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

graph = build_graph()
orchestrator = build_orchestrator()


class ChatRequest(BaseModel):
    message: str

class StatusUpdate(BaseModel):
    link: str
    status: str


@app.on_event("startup")
def start():
    start_scheduler()


# ─── Dashboard API ────────────────────────────────────────────────────────────

@app.get("/api/jobs")
def get_dashboard_jobs():
    try:
        conn=get_connection()
        cursor=conn.cursor()
        cursor.execute("SELECT * FROM jobs ORDER BY score DESC, created_at DESC")
        cols = [col[0] for col in cursor.description]
        return [dict(zip(cols, row)) for row in cursor.fetchall()]
    except Exception as e:
        conn.rollback()
        return []


@app.get("/api/stats")
def get_stats():
    try:
        conn=get_connection()
        cursor=conn.cursor()
        cursor.execute("""
            SELECT
                COUNT(*) as total,
                COUNT(*) FILTER (WHERE status = 'not applied') as matched,
                COUNT(*) FILTER (WHERE status = 'applied') as applied,
                COUNT(*) FILTER (WHERE status = 'interview') as interviews,
                COUNT(*) FILTER (WHERE status = 'rejected') as rejected
            FROM jobs
        """)
        row = cursor.fetchone()
        cols = [col[0] for col in cursor.description]
        return dict(zip(cols, row))
    except Exception as e:
        conn.rollback()
        return {"total": 0, "matched": 0, "applied": 0, "interviews": 0, "rejected": 0}


@app.post("/api/jobs/status")
def update_status_api(req: StatusUpdate):
    try:
        conn=get_connection()
        cursor=conn.cursor()
        cursor.execute("UPDATE jobs SET status = %s WHERE link = %s", (req.status, req.link))
        conn.commit()
        return {"msg": "updated"}
    except Exception as e:
        conn.rollback()
        return {"error": str(e)}


# ─── Pipeline ─────────────────────────────────────────────────────────────────

@app.post("/run-jobs")
def run_jobs():
    run_pipeline()
    return {"msg": "pipeline executed"}


@app.post("/api/sync-emails")
def sync_emails_api():
    try:
        from app.services.email_service import sync_job_status
        import threading
        # Run in background to not block the UI (it might open a browser for auth)
        threading.Thread(target=sync_job_status).start()
        return {"msg": "Email sync started"}
    except Exception as e:
        return {"error": str(e)}


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    os.makedirs("temp", exist_ok=True)
    path = f"temp/{file.filename}"
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    delete_resume()
    docs = load_resume(path)
    ingest_documents(docs)
    return {"msg": "uploaded"}


@app.post("/ask")
async def ask(q: str):
    res = graph.invoke({"question": q})
    return {"answer": res["answer"]}


@app.delete("/api/jobs")
def delete_job_api(link: str):
    try:
        conn=get_connection()
        cursor=conn.cursor()
        cursor.execute("DELETE FROM jobs WHERE link = %s", (link,))
        conn.commit()
        return {"msg": "deleted"}
    except Exception as e:
        conn.rollback()
        return {"error": str(e)}


# ─── Chat (Orchestrator) ─────────────────────────────────────────────────────

@app.post("/chat")
async def chat(req: ChatRequest):
    """
    Main chat endpoint — routes user message through the sequential orchestrator.
    """
    initial_state = {
        "user_message": req.message,
        "plan": [],
        "current_step": 0,
        "job_queries": [],
        "job_locations": [],
        "match_threshold": 80,
        "jobs": [],
        "matched_jobs": [],
        "response": ""
    }

    try:
        result = orchestrator.invoke(initial_state)
        return {
            "message": result.get("response", "Task completed."),
            "matched_jobs": result.get("matched_jobs", []),
            "jobs_found_count": len(result.get("jobs", [])),
            "steps_executed": result.get("current_step", 0),
            "plan": result.get("plan", [])
        }
    except Exception as e:
        return {"message": f"Error: {str(e)}", "matched_jobs": [], "jobs_found_count": 0, "steps_executed": 0, "plan": []}
