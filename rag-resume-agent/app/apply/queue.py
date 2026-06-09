# Application Queue - reads matched jobs, filters already-attempted ones,
# and merges status updates throughout the apply lifecycle.

import uuid
from datetime import datetime
from app.db import get_connection
from app.apply.ats_detector import detect_ats,is_notify_only

# Read-------------------------

def get_apply_queue(max_items: int =10)->list[dict]:
    """Returns jobs that are ready to be auto-applied
    Excludes:
    - jobs already submitted or in-progress
    - notify_only platforms (Toptal, Upwork)
    - jobs that failed 3+times (give up)

    Args:
        max_items (int, optional): _description_. Defaults to 10.

    Returns:
        list[dict]: _description_
    """
    
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    SELECT j.link,j.title,j.company,j.score,j.query
                    FROM jobs j
                    WHERE j.status = 'not applied'
                    AND NOT EXISTS(
                        SELECT 1 from job_applications a 
                        WHERE a.job_link = j.link
                        AND a.status IN ('submitted','in_progress','skipped')
                    )
                    AND NOT EXISTS(
                        SELECT 1 FROM job_applications a WHERE a.job_link = j.link AND a.attempts>=3
                    )
                    ORDER by j.score DESC, j.created_at DESC
                    LIMIT %s
                    """,(max_items,))
        cols = [c[0] for c in cur.description]
        rows =[dict(zip(cols,row)) for row in cur.fetchall()]
    finally:
        conn.close()
        
    # Attach ATS type and filter out notify-only
    result =[]
    for row in rows:
        ats = detect_ats(row["link"])
        if ats == "notify_only":
            print(f"Skipping notify-only platform for {row['link']}")
            continue
        row["ats"] = ats
        result.append(row)

    return result

def get_pending_applications() -> list[dict]:
    """Returns all queued/failed (retryable) application records."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    SELECT * from job_applications WHERE status IN ('queued','failed') AND attempts <3 ORDER BY created_at ASC
                    """)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols,row)) for row in cur.fetchall()]
    finally:
        conn.close()
        
        
#---Write--------------

def enqueue_job(job_link:str,ats_type:str = None)->str:
    """
    Add a job to the application queue.
    Safe to call multiple times - skips if already queued/submitted
    Returns the application record id.
    """
    if ats_type is None:
        ats_type = detect_ats(job_link)
        
    conn = get_connection()
    try:
        cur = conn.cursor()
        # Check if already exists
        cur.execute("SELECT id, status FROM job_applications WHERE job_link = %s",(job_link,))
        existing = cur.fetchone()
        if existing:
            return existing[0]
        
        app_id = str(uuid.uuid4())
        cur.execute("""
                    INSERT INTO job_applications (id,job_link,ats_type, status)
                    VALUES (%s,%s,%s,'queued')
                    """,(app_id,job_link,ats_type))
        conn.commit()
        return app_id
    finally:
        conn.close()
        
def update_status(job_link:str, status: str, error: str = None,cover_letter:str=None,resume_path:str=None):
    """Update application status. Call this from every handler."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    UPDATE job_applications
                    SET status = %s,
                        error = %s,
                        cover_letter = COALESCE(%s,cover_letter),
                        resume_path = COALESCE(%s,resume_path),
                        applied_at = CASE WHEN %s = 'submitted' THEN NOW() ELSE applied_at END,
                        attempts = attempts + 1,
                        updated_at = NOW()
                        WHERE job_link = %s
                        """, (status,error,cover_letter,resume_path,status,job_link))
        conn.commit()
    finally:
        conn.close()
        
def mark_submitted(job_link: str, cover_letter: str=None,resume_path:str = None):
    update_status(job_link,"submitted",cover_letter=cover_letter,resume_path=resume_path)
    #Also filp the jobs table
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE jobs SET status = 'applied' WHERE link =%s",(job_link,))
        conn.commit()
    finally:
        conn.close()
        
def mark_failed(job_link: str, error:str):
    update_status(job_link,"failed",error=error)
    
def mark_skipped(job_link:str,reason:str):
    update_status(job_link,"skipped",error=reason)