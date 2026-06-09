from fastapi import FastAPI, UploadFile, File, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import os, shutil, json, asyncio, threading
from datetime import datetime
from app.config import init_vertex
from app.utils.parser import load_resume
from app.rag.ingest import ingest_documents,delete_resume
from app.rag.agent import build_graph
from app.scheduler import start_scheduler
from app.services.job_pipeline import run_pipeline
from app.db import get_connection
from app.orchestrator.streaming_orchestrator import stream_orchestrator
from app.services.notification_service import (
    get_all, get_unread_count, mark_read, mark_all_read
)

from app.apply.account_store import (
    list_platforms, set_credentials, delete_credentials, populate_from_env
)


from app.utils.app_logger import setup_logging
setup_logging()

init_vertex()
app = FastAPI(title="Job Application Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

graph = build_graph()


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


# ── In-memory pipeline state ──────────────────────────────────────────────────
_pipeline_state = {
    "running":    False,
    "phase":      "idle",      # idle | scraping | matching | outreach | done | error
    "started_at": None,
    "jobs_found": 0,
    "jobs_matched": 0,
    "jobs_queued": 0,
    "error":      None,
}

def _run_full_pipeline():
    """Runs scrape → match → outreach → enqueue in background. Updates _pipeline_state."""
    import threading
    from datetime import datetime

    def _worker():
        global _pipeline_state
        _pipeline_state.update(
            running=True, phase="scraping",
            started_at=datetime.now().isoformat(),
            jobs_found=0, jobs_matched=0, jobs_queued=0, error=None,
        )
        try:
            # Delegate entirely to the canonical pipeline so logic is never duplicated
            run_pipeline()
            _pipeline_state.update(phase="done", running=False)

            # Run apply worker immediately after pipeline finishes
            try:
                from app.workers.application_worker import run_worker
                asyncio.run(run_worker())
            except Exception as e:
                print(f"[Pipeline] Apply worker error: {e}")

        except Exception as e:
            _pipeline_state.update(phase="error", running=False, error=str(e)[:200])
            print(f"[Pipeline] Fatal error: {e}")

    threading.Thread(target=_worker, daemon=True).start()


@app.post("/api/pipeline/run")
def api_run_pipeline():
    """Trigger full pipeline (scrape → match → outreach → apply) in background."""
    if _pipeline_state["running"]:
        return {"status": "already_running", "state": _pipeline_state}
    _run_full_pipeline()
    return {"status": "started"}


@app.get("/api/pipeline/status")
def api_pipeline_status():
    """Poll for current pipeline progress."""
    return _pipeline_state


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
    # Clear both caches so next run re-reads the new document
    from app.apply.candidate_profile import invalidate_profile_cache
    invalidate_profile_cache()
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


# ─── Chat ( Streaming Orchestrator) ─────────────────────────────────────────────────────

@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
   return StreamingResponse(
       stream_orchestrator(req.message),
       media_type="text/event-stream",
       headers={
           "Cache-Control": "no-cache",
           "X-Accel-Buffering": "no",
           "Connection": "Keep-alive"
       }
       )
   


# Add these endpoints

@app.get("/api/notifications/stream")
async def notification_stream():
    """SSE stream — pushes new notifications to frontend in real-time."""
    last_ts = None

    async def generator():
        nonlocal last_ts
        count = get_unread_count()
        yield f"event: init\ndata: {json.dumps({'unread_count': count})}\n\n"

        while True:
            try:
                conn = get_connection()
                cur  = conn.cursor()
                if last_ts:
                    cur.execute("""
                        SELECT id, type, title, body, metadata, is_read, created_at
                        FROM notifications
                        WHERE created_at > %s
                        ORDER BY created_at ASC
                    """, (last_ts,))
                else:
                    cur.execute("""
                        SELECT id, type, title, body, metadata, is_read, created_at
                        FROM notifications
                        WHERE is_read = FALSE
                        ORDER BY created_at DESC LIMIT 1
                    """)
                rows = cur.fetchall()
                cols = [c[0] for c in cur.description]
                conn.close()

                for row in rows:
                    n               = dict(zip(cols, row))
                    n["metadata"]   = json.loads(n["metadata"]) if n["metadata"] else {}
                    n["created_at"] = n["created_at"].isoformat()
                    last_ts         = n["created_at"]
                    yield f"event: notification\ndata: {json.dumps(n)}\n\n"

            except Exception as e:
                yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"

            await asyncio.sleep(3)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )

@app.get("/api/notifications")
def get_notifications(limit: int = 50):
    return get_all(limit)

@app.post("/api/notifications/{notification_id}/read")
def read_one(notification_id: str):
    mark_read(notification_id)
    return {"msg": "marked read"}

@app.post("/api/notifications/read-all")
def read_all():
    mark_all_read()
    return {"msg": "all marked read"}

@app.post("/api/outreach/run-worker")
async def trigger_worker_manually(background_tasks: BackgroundTasks):
    """Manually trigger the LinkedIn worker from the dashboard."""
    import threading
    from app.workers.linkedin_worker import run_worker

    def _run_in_thread():
        asyncio.run(run_worker())

    background_tasks.add_task(threading.Thread(target=_run_in_thread).start)
    return {"msg": "LinkedIn worker started"}



@app.post("/api/apply/run-worker")
async def trigger_apply_worker(background_tasks: BackgroundTasks):
    """Manually trigger the application worker from the dashboard."""
    import threading
    from app.workers.application_worker import run_worker

    def _run():
        asyncio.run(run_worker())

    background_tasks.add_task(threading.Thread(target=_run).start)
    return {"msg": "Application worker started"}


@app.get("/api/apply/queue")
def get_apply_queue_api():
    """Returns current application queue status for the dashboard."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                a.ats_type,
                a.status,
                a.attempts,
                a.applied_at,
                a.error,
                j.title,
                j.company,
                j.score
            FROM job_applications a
            LEFT JOIN jobs j ON j.link = a.job_link
            ORDER BY a.created_at DESC
            LIMIT 50
        """)
        cols = [c[0] for c in cur.description]
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            if d.get("applied_at"):
                d["applied_at"] = d["applied_at"].isoformat()
            rows.append(d)
        return rows
    except Exception as e:
        return {"error": str(e)}
    finally:
        conn.close()


@app.get("/api/apply/stats")
def get_apply_stats():
    """Returns application statistics for the dashboard."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                COUNT(*)                                          AS total,
                COUNT(*) FILTER (WHERE status = 'queued')        AS queued,
                COUNT(*) FILTER (WHERE status = 'in_progress')   AS in_progress,
                COUNT(*) FILTER (WHERE status = 'submitted')     AS submitted,
                COUNT(*) FILTER (WHERE status = 'failed')        AS failed,
                COUNT(*) FILTER (WHERE status = 'skipped')       AS skipped,
                COUNT(*) FILTER (
                    WHERE status = 'submitted'
                    AND applied_at::date = CURRENT_DATE
                )                                                AS submitted_today
            FROM job_applications
        """)
        row  = cur.fetchone()
        cols = [c[0] for c in cur.description]
        return dict(zip(cols, row))
    except Exception as e:
        return {"error": str(e)}
    finally:
        conn.close()



# ── Account management ─────────────────────────────────────────────────────

@app.get("/api/accounts")
def api_list_accounts():
    """List all platforms with stored (encrypted) credentials."""
    return {"accounts": list_platforms()}


@app.post("/api/accounts")
def api_set_account(body: dict):
    """
    Upsert credentials for a platform.
    Body: { "platform": "naukri", "email": "...", "password": "...", "extra_data": {} }
    """
    platform = body.get("platform", "").strip().lower()
    email    = body.get("email", "").strip()
    password = body.get("password", "")
    extra    = body.get("extra_data", {})

    if not platform or not email or not password:
        raise HTTPException(status_code=400, detail="platform, email, and password are required")

    set_credentials(platform, email, password, extra)
    return {"status": "saved", "platform": platform}


@app.delete("/api/accounts/{platform}")
def api_delete_account(platform: str):
    """Remove stored credentials for a platform."""
    deleted = delete_credentials(platform.lower())
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No credentials stored for '{platform}'")
    return {"status": "deleted", "platform": platform}


@app.get("/api/logs/summary")
def api_logs_summary():
    """Returns a summary of the structured jobs.jsonl event log for debugging."""
    from app.utils.log_analyzer import summarize_job_events, analyze_recent_logs
    return {
        "job_events":    summarize_job_events(last_n=1000),
        "recent_errors": analyze_recent_logs(lines=200),
    }


@app.get("/api/logs/raw")
def api_logs_raw(lines: int = 100):
    """Returns last N lines of rag_agent.log as plain text for the dashboard."""
    from app.utils.app_logger import get_log_path
    path = get_log_path()
    if not path.exists():
        return {"lines": []}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
        return {"lines": [l.rstrip() for l in all_lines[-lines:]]}
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/accounts/populate-from-env")
def api_populate_from_env():
    """
    One-shot migration: move PLATFORM_EMAIL / PLATFORM_PASSWORD env vars into
    the encrypted DB store. Safe to call multiple times (upsert).
    """
    summary = populate_from_env()
    return {"summary": summary}


# ── Apply Control Panel ────────────────────────────────────────────────────────

# Per-platform in-memory worker state
_platform_worker_state: dict[str, dict] = {}


@app.get("/api/apply/queue-counts")
def get_queue_counts():
    """Queued job counts per ats_type — used by the Apply Control panel."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT ats_type, COUNT(*) AS cnt
            FROM job_applications
            WHERE status IN ('queued', 'failed')
              AND attempts < 3
            GROUP BY ats_type
            ORDER BY cnt DESC
        """)
        counts = {row[0]: row[1] for row in cur.fetchall()}
        return {"counts": counts, "total": sum(counts.values())}
    except Exception as e:
        return {"error": str(e), "counts": {}, "total": 0}
    finally:
        conn.close()


@app.post("/api/apply/trigger/{platform}")
async def trigger_platform_worker(platform: str, background_tasks: BackgroundTasks):
    """
    Trigger the apply worker for a specific platform.
    LinkedIn uses the one-session worker; all others use the generic filtered worker.
    """
    platform = platform.lower()

    if _platform_worker_state.get(platform, {}).get("running"):
        return {"status": "already_running", "platform": platform}

    _platform_worker_state[platform] = {
        "running": True,
        "started_at": datetime.now().isoformat(),
        "last_result": None,
    }

    if platform == "linkedin":
        def _run_linkedin():
            try:
                from app.workers.linkedin_apply_worker import run_linkedin_apply_worker
                result = asyncio.run(run_linkedin_apply_worker())
                _platform_worker_state[platform].update(running=False, last_result=result)
            except Exception as e:
                _platform_worker_state[platform].update(running=False, error=str(e)[:200])

        background_tasks.add_task(threading.Thread(target=_run_linkedin, daemon=True).start)

    else:
        def _run_platform():
            try:
                from app.workers.application_worker import run_worker_for_platform
                result = asyncio.run(run_worker_for_platform(platform))
                _platform_worker_state[platform].update(running=False, last_result=result)
            except Exception as e:
                _platform_worker_state[platform].update(running=False, error=str(e)[:200])

        background_tasks.add_task(threading.Thread(target=_run_platform, daemon=True).start)

    return {"status": "started", "platform": platform}


@app.get("/api/apply/worker-status")
def get_worker_status():
    """Current running state for each platform worker."""
    return _platform_worker_state


