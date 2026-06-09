import json
import uuid
from datetime import date
from mcp.server.fastmcp import FastMCP
from dotenv import load_dotenv
from app.db import get_connection

load_dotenv()

mcp = FastMCP("LinkedIn Outreach")


@mcp.tool()
def find_recruiters(company_name: str) -> list:
    """Find people already contacted or logged at a company from the outreach log."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT name, profile_url, headline, action_type, status, created_at
            FROM linkedin_outreach_log
            WHERE LOWER(company) = LOWER(%s)
            ORDER BY created_at DESC
            LIMIT 20
        """, (company_name,))
        cols = [c[0] for c in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
        if not rows:
            return [{"message": f"No outreach contacts found for {company_name}. Queue an outreach task to find people."}]
        return rows
    finally:
        conn.close()


@mcp.tool()
def send_connection_request(profile_url: str, message: str, company: str = "", job_link: str = "") -> str:
    """Queue a LinkedIn connection request to a specific profile. The worker will execute it."""
    task_id = str(uuid.uuid4())
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO outreach_tasks (id, job_link, company, job_title, action_type, generated_message)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (task_id, job_link, company, "", "search_and_connect", message))
        conn.commit()
        return json.dumps({
            "status": "queued",
            "task_id": task_id,
            "profile_url": profile_url,
            "message": "Connection request queued. Worker will send it within 3 hours."
        })
    finally:
        conn.close()


@mcp.tool()
def queue_outreach_for_company(company: str, job_title: str, job_link: str,
                                connection_note: str, referral_message: str) -> str:
    """Queue both outreach tasks for a company: find new people + message existing connections."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        id1 = str(uuid.uuid4())
        id2 = str(uuid.uuid4())
        cur.execute("""
            INSERT INTO outreach_tasks (id, job_link, company, job_title, action_type, generated_message)
            VALUES (%s, %s, %s, %s, %s, %s),
                   (%s, %s, %s, %s, %s, %s)
        """, (
            id1, job_link, company, job_title, "search_and_connect",          connection_note,
            id2, job_link, company, job_title, "message_existing_connections", referral_message,
        ))
        conn.commit()
        return json.dumps({
            "status": "queued",
            "tasks_created": 2,
            "task_ids": [id1, id2],
            "company": company,
            "message": f"Outreach queued for {company}. Worker runs every 3 hours."
        })
    finally:
        conn.close()


@mcp.tool()
def get_outreach_status(company: str = "") -> list:
    """Get the status of outreach tasks. Pass a company name to filter, or leave empty for all recent tasks."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if company:
            cur.execute("""
                SELECT id, company, job_title, action_type, status, attempts, created_at, executed_at
                FROM outreach_tasks
                WHERE LOWER(company) = LOWER(%s)
                ORDER BY created_at DESC LIMIT 20
            """, (company,))
        else:
            cur.execute("""
                SELECT id, company, job_title, action_type, status, attempts, created_at, executed_at
                FROM outreach_tasks
                ORDER BY created_at DESC LIMIT 20
            """)
        cols = [c[0] for c in cur.description]
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            d["created_at"]  = d["created_at"].isoformat()  if d["created_at"]  else None
            d["executed_at"] = d["executed_at"].isoformat() if d["executed_at"] else None
            rows.append(d)
        return rows
    finally:
        conn.close()


@mcp.tool()
def get_daily_limits() -> dict:
    """Return today's LinkedIn connection and message counts vs daily limits."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT connections_sent, messages_sent
            FROM linkedin_daily_limits
            WHERE date = %s
        """, (date.today(),))
        row = cur.fetchone()
        connections_sent = row[0] if row else 0
        messages_sent    = row[1] if row else 0
        return {
            "date":                  str(date.today()),
            "connections_sent":      connections_sent,
            "connections_remaining": max(0, 15 - connections_sent),
            "connections_limit":     15,
            "messages_sent":         messages_sent,
            "messages_remaining":    max(0, 20 - messages_sent),
            "messages_limit":        20,
        }
    finally:
        conn.close()


@mcp.tool()
def get_outreach_log(company: str = "", limit: int = 20) -> list:
    """Get the detailed outreach activity log showing who was contacted and the outcome."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if company:
            cur.execute("""
                SELECT name, profile_url, headline, action_type, status,
                       connection_note, referral_msg, reason_skipped, created_at
                FROM linkedin_outreach_log
                WHERE LOWER(company) = LOWER(%s)
                ORDER BY created_at DESC LIMIT %s
            """, (company, limit))
        else:
            cur.execute("""
                SELECT name, profile_url, headline, action_type, status,
                       connection_note, referral_msg, reason_skipped, created_at
                FROM linkedin_outreach_log
                ORDER BY created_at DESC LIMIT %s
            """, (limit,))
        cols = [c[0] for c in cur.description]
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            d["created_at"] = d["created_at"].isoformat() if d["created_at"] else None
            rows.append(d)
        return rows
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run()
