import json, uuid
from app.rag.model import get_llm
from app.db import get_connection
from app.config import init_vertex
from app.linkedin.message_gen import generate_connection_note, generate_referral_message
from app.services.notification_service import create_notification, NotifType

init_vertex()


def _queue_task(job_link: str, company: str, job_title: str,
                action_type: str, generated_message: str) -> str:
    task_id = str(uuid.uuid4())
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO outreach_tasks (id, job_link, company, job_title, action_type, generated_message)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (task_id, job_link, company, job_title, action_type, generated_message))
        conn.commit()
    finally:
        conn.close()
    return task_id


def _get_resume_summary() -> str:
    try:
        from app.rag.retriever import hybrid_retriever
        return hybrid_retriever("skills experience background summary")
    except Exception:
        return ""


def _queue_for_job(job: dict, resume_summary: str) -> dict:
    """Queue both outreach tasks for a single job. Returns queued info."""
    company   = job.get("company", "")
    job_link  = job.get("link", "")
    job_title = job.get("title", "")
    if not company or not job_link:
        return {}
    note    = generate_connection_note("there", company, job_title, resume_summary)
    ref_msg = generate_referral_message("there", company, job_title, job_link,
                                        resume_summary, is_new_connection=False)
    id1 = _queue_task(job_link, company, job_title, "search_and_connect",          note)
    id2 = _queue_task(job_link, company, job_title, "message_existing_connections", ref_msg)
    return {"company": company, "job_title": job_title, "task_ids": [id1, id2]}


async def handle_task(task_message: str) -> str:
    try:
        ctx = json.loads(task_message)
    except Exception:
        return json.dumps({"error": "Invalid task format — expected JSON context"})

    company        = ctx.get("company", "")
    job_title      = ctx.get("job_title", "")
    job_link       = ctx.get("job_link", "")
    resume_summary = ctx.get("resume_summary") or _get_resume_summary()

    # When called from the orchestrator, jobs come via matched_jobs or found_jobs
    jobs_to_queue = (
        ctx.get("matched_jobs", []) or
        ctx.get("found_jobs", [])
    )

    # Case 1: explicit single company+job_link provided
    if company and job_link:
        note    = generate_connection_note("there", company, job_title, resume_summary)
        ref_msg = generate_referral_message("there", company, job_title, job_link,
                                            resume_summary, is_new_connection=False)
        id1 = _queue_task(job_link, company, job_title, "search_and_connect",          note)
        id2 = _queue_task(job_link, company, job_title, "message_existing_connections", ref_msg)
        print(f"[Outreach Agent] Queued 2 tasks for {company}.")
        return json.dumps({
            "status":        "queued",
            "tasks_created": 2,
            "task_ids":      [id1, id2],
            "company":       company,
            "job_title":     job_title,
            "message":       f"Queued outreach for {company}. Worker will send requests within 3 hours."
        })

    # Case 2: batch mode — queue outreach for all matched/found jobs (max 5 per run)
    if jobs_to_queue:
        queued = []
        for job in jobs_to_queue[:5]:
            info = _queue_for_job(job, resume_summary)
            if info:
                queued.append(info)
        print(f"[Outreach Agent] Queued outreach for {len(queued)} companies.")
        return json.dumps({
            "status":        "queued",
            "tasks_created": len(queued) * 2,
            "queued_for":    queued,
            "message":       f"Queued outreach for {len(queued)} companies. Worker runs every 3 hours."
        })

    return json.dumps({"error": "No jobs to queue outreach for. Provide company+job_link or run job matching first."})
