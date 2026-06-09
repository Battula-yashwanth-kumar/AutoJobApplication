import uuid, json
from datetime import datetime
from app.db import get_connection


class NotifType:
    CONNECTION_SENT     = "connection_sent"
    CONNECTION_ACCEPTED = "connection_accepted"
    REFERRAL_SENT       = "referral_sent"
    REFERRAL_RESPONSE   = "referral_response"
    JOB_MATCHED         = "job_matched"
    JOB_APPLIED         = "job_applied"
    EMAIL_RECEIVED      = "email_received"
    # Failure alerts — shown with red indicator in UI
    SCRAPER_FAILED      = "scraper_failed"
    APPLY_FAILED        = "apply_failed"
    SCRIPT_ERROR        = "script_error"


_TITLES = {
    NotifType.CONNECTION_SENT:     "Connection request sent",
    NotifType.CONNECTION_ACCEPTED: "Connection accepted!",
    NotifType.REFERRAL_SENT:       "Referral request sent",
    NotifType.REFERRAL_RESPONSE:   "Response received",
    NotifType.JOB_MATCHED:         "New job matched",
    NotifType.JOB_APPLIED:         "Applied to job",
    NotifType.EMAIL_RECEIVED:      "Email update",
    NotifType.SCRAPER_FAILED:      "Scraper failure detected",
    NotifType.APPLY_FAILED:        "Application failure detected",
    NotifType.SCRIPT_ERROR:        "Script error — action needed",
}


def create_notification(type: str, body: str, metadata: dict = {}) -> dict:
    notif_id = str(uuid.uuid4())
    conn     = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO notifications (id, type, title, body, metadata)
            VALUES (%s, %s, %s, %s, %s)
        """, (notif_id, type, _TITLES.get(type, type), body, json.dumps(metadata)))
        conn.commit()
    finally:
        conn.close()
    print(f"[Notification] {_TITLES.get(type, type)} — {body}")
    return {"id": notif_id, "type": type, "body": body}


def get_all(limit: int = 50) -> list[dict]:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, type, title, body, metadata, is_read, created_at
            FROM notifications
            ORDER BY created_at DESC LIMIT %s
        """, (limit,))
        cols = [c[0] for c in cur.description]   # fixed: was cur.descritpion
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            m = d["metadata"]
            d["metadata"] = m if isinstance(m, dict) else (json.loads(m) if m else {})
            d["created_at"] = d["created_at"].isoformat()
            rows.append(d)
        return rows
    finally:
        conn.close()


def get_unread_count() -> int:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM notifications WHERE is_read = FALSE")
        return cur.fetchone()[0]
    finally:
        conn.close()


def mark_read(notification_id: str):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE notifications SET is_read = TRUE WHERE id = %s",
            (notification_id,)
        )
        conn.commit()
    finally:
        conn.close()


def mark_all_read():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE notifications SET is_read = TRUE WHERE is_read = FALSE")
        conn.commit()
    finally:
        conn.close()
