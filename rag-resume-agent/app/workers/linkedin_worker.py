"""
Standalone worker — processes outreach_tasks from DB.
Run: python -m app.workers.linkedin_worker
Cloud: deploy as Cloud Run Job, triggered every 30 min.
"""

import asyncio,os,sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__),"../../../"))
from app.config import init_vertex

init_vertex()

from playwright.async_api import async_playwright
from app.db import get_connection
from app.linkedin.browser import get_browser_context,ensure_logged_in
from app.linkedin.actions import (
    run_search_and_connect,
    run_message_existing_connections
)
from app.linkedin.actions import log_outreach
from app.linkedin.actions import send_message_to_profile
from app.linkedin.message_gen import generate_referral_message
from app.linkedin.safety import can_send_message,increment_connections,increment_messages
from app.services.notification_service import create_notification, NotifType
from app.rag.retriever import hybrid_retriever

def _get_resume_summary() -> str:
    try:
        docs = hybrid_retriever("skills experience background")
        return docs
    except Exception:
        return " "
    
def _fetch_pending_tasks(limit: int =10) -> list[tuple]:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    SELECT id,job_link, company, job_title, action_type,generated_message
                    FROM outreach_tasks
                    WHERE status = 'pending' AND attempts <3
                    ORDER BY created_at ASC
                    LIMIT %s
                    """, (limit,))
        return cur.fetchall()
    finally:
        conn.close()
        

def _fetch_pending_connections()-> list[tuple]:
    """Check if any connection requests were accpted."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    SELECT id,job_link, company, profile_url,name
                    FROM linkedin_outreach_log
                    WHERE action_type = 'connection_request'
                    AND status = 'pending'
                    """,)
        return cur.fetchall()
    finally:
        conn.close()
        
def _update_task_status(task_id: str, status:str, result: str =""):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    UPDATE outreach_tasks
                    SET status = %s,
                        result = %s,
                        attempts = attempts + 1,
                        executed_at = NOW()
                    WHERE id =%s
                    """, (status,result,task_id))
        conn.commit()
    finally:
        conn.close()
    
def _update_log_status(log_id: str, status:str):
    conn =get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    UPDATE linkedin_outreach_log
                    SET status = %s,
                        updated_at = Now()
                    WHERE id = %s
                    """, (status,log_id))
        conn.commit()
    finally:
        conn.close()
        
def _get_job_title(job_link: str) -> str:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT title FROM jobs WHERE link = %s",(job_link,))
        row = cur.fetchone()
        return row[0] if row else "the role"
    finally:
        conn.close()
        
async def monitor_accepted_connections(page,resume_summary:str):
    """Check if pending connection requests were accepted -> send referral."""
    pending = _fetch_pending_connections()
    if not pending:
        print("[Worker] No pending connections to monitor.")
        return
    
    print(f"[Worker] Monitoring {len(pending)} pending connections...")
    for log_id, job_link, company, profile_url,name in pending:
        from playwright.async_api import Page
        await page.goto(profile_url)
        await asyncio.sleep(2)
        
        if await page.locator('button:has-text("Message")').first.is_visible():
            print(f"[Worker] {name} accepted ! Sending referral...")
            _update_log_status(log_id,"accepted")
            
            create_notification(
                type=NotifType.CONNECTION_ACCEPTED,
                body = f"{name} at {company} accepted your connection request!",
                metadata={"profile_url": profile_url,"company": company, "job_link": job_link}
            )
            
            if not can_send_message():
                print("[Worker] Message limit reached.")
                break
            
            job_title =_get_job_title(job_link)
            msg  = generate_referral_message(name,company,job_title, job_link,resume_summary,is_new_connection=True)
            result = await send_message_to_profile(page,profile_url,msg)
            
            if result["status"] == "sent":
                increment_messages()
                log_outreach(
                    log_id,job_link,company,
                    {"profile_url": profile_url, "name": name, "headline": ""},
                    "message_sent", "messaged", referral_msg=msg
                )
                create_notification(
                    type = NotifType.REFERRAL_SENT,
                     body     = f"Sent referral request to {name} at {company} after they accepted",
                    metadata = {"profile_url": profile_url, "company": company,
                                "job_link": job_link}
                )
                
        await asyncio.sleep(3)
        
async def run_worker():
    tasks = _fetch_pending_tasks()
    resume_summary = _get_resume_summary()
    if not tasks:
        print("[Worker] No pending tasks found.")
        return
    
    print(f"[Worker] Processing {len(tasks)} tasks...")
    async with async_playwright() as p:
        context = await get_browser_context(p)
        page = await ensure_logged_in(context)
        
        # first : check accepted connections -> send referrals
        await monitor_accepted_connections(page,resume_summary)
        
        # then : process queued tasks
        for row in tasks:
            task_id,job_link,company, job_title, action_type, _ = row
            _update_task_status(task_id,"running")
            
            try:
                if action_type == "search_and_connect":
                    await run_search_and_connect(
                        page,task_id,company,job_title,job_link,resume_summary
                    )
                    
                elif action_type == "message_existing_connections":
                    await run_message_existing_connections(
                        page,task_id,company,job_title,job_link,resume_summary
                    )
                else:
                    print(f"[Worker] Unknow action: {action_type}")
                    
                _update_task_status(task_id,"done","completed")
            
            except Exception as e :
                print(f"[Worker] Task {task_id} failed: {e}")
                _update_task_status(task_id,"failed",str(e))
        await context.close()
    print("[Worker] Done.")


if __name__ == "__main__":
    asyncio.run(run_worker())
