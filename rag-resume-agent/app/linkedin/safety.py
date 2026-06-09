from datetime import date
from app.db import get_connection

MAX_CONNECTIONS_PER_DAY = 15
MAX_MESSAGES_PER_DAY    = 20


def _ensure_today_row(cur):
    cur.execute("""
        INSERT INTO linkedin_daily_limits (date)
        VALUES (%s)
        ON CONFLICT (date) DO NOTHING
    """, (date.today(),))


def can_send_connection() -> bool:
    conn = get_connection()
    try:
        cur = conn.cursor()
        _ensure_today_row(cur)
        conn.commit()
        cur.execute(
            "SELECT connections_sent FROM linkedin_daily_limits WHERE date = %s",
            (date.today(),)
        )
        row = cur.fetchone()
        return (row[0] if row else 0) < MAX_CONNECTIONS_PER_DAY
    finally:
        conn.close()


def can_send_message() -> bool:
    conn = get_connection()
    try:
        cur = conn.cursor()
        _ensure_today_row(cur)
        conn.commit()
        cur.execute(
            "SELECT messages_sent FROM linkedin_daily_limits WHERE date = %s",
            (date.today(),)
        )
        row = cur.fetchone()
        return (row[0] if row else 0) < MAX_MESSAGES_PER_DAY
    finally:
        conn.close()


def increment_connections():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO linkedin_daily_limits (date, connections_sent)
            VALUES (%s, 1)
            ON CONFLICT (date) DO UPDATE
            SET connections_sent = linkedin_daily_limits.connections_sent + 1
        """, (date.today(),))
        conn.commit()
    finally:
        conn.close()


def increment_messages():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO linkedin_daily_limits (date, messages_sent)
            VALUES (%s, 1)
            ON CONFLICT (date) DO UPDATE
            SET messages_sent = linkedin_daily_limits.messages_sent + 1
        """, (date.today(),))
        conn.commit()
    finally:
        conn.close()


def already_contacted(profile_url: str) -> bool:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 1 FROM linkedin_outreach_log
            WHERE profile_url = %s
              AND action_type IN ('connection_request', 'message_sent')
        """, (profile_url,))
        return cur.fetchone() is not None
    finally:
        conn.close()


def already_asked_referral(profile_url: str, job_link: str) -> bool:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 1 FROM linkedin_outreach_log
            WHERE profile_url = %s
              AND job_link    = %s
              AND action_type = 'message_sent'
        """, (profile_url, job_link))
        return cur.fetchone() is not None
    finally:
        conn.close()
