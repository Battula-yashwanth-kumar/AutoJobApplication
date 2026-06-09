import uuid
from app.db import get_connection

def get_all_jobs():
    """Fetch all jobs from the database for the dashboard."""
    conn=get_connection()
    cursor=conn.cursor()
    cursor.execute("SELECT * FROM jobs ORDER BY score DESC, created_at DESC")
    cols = [col[0] for col in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]

def job_exists(link):
    conn=get_connection()
    cursor=conn.cursor()
    cursor.execute(
        "SELECT 1 FROM jobs WHERE link=%s", (link,)
    )
    return cursor.fetchone() is not None

# app/services/job_service.py
def save_job(job):
    conn = get_connection()
    cursor = conn.cursor()
    job_id = job.get("id", str(uuid.uuid4()))
    cursor.execute("""
    INSERT INTO jobs
        (id, title, company, description, link, score,
         matching_skills, missing_skills, query, summary, status,
         apply_url, easy_apply, platform)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    ON CONFLICT (link) DO NOTHING
    """, (
        job_id,
        job["title"],
        job["company"],
        job["description"],
        job["link"],
        job["score"],
        str(job.get("matching_skills", [])),
        str(job.get("missing_skills", [])),
        job.get("query", ""),
        job.get("summary", ""),
        job.get("status", "not applied"),
        job.get("apply_url") or job["link"],
        job.get("easy_apply", True),
        job.get("platform", ""),
    ))
    conn.commit()
    return job_id



def update_job_status(company_name,title,new_status):
    """ Matches jobs by Company name and job title since emails don't have links.  """

    conn=get_connection()
    cursor=conn.cursor()
    cursor.execute("""
     UPDATE jobs SET status = %s WHERE company ILIKE %s AND title ILIKE %s

    """,(new_status,f"%{company_name}%",f"%{title}%"))
    conn.commit()
    return cursor.rowcount > 0

