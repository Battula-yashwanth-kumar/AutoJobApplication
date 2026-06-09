import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    "host": os.getenv("POSTGRES_HOST"),
    "database": os.getenv("POSTGRES_DB"),
    "user": os.getenv("POSTGRES_USER"),
    "password": os.getenv("POSTGRES_PASSWORD"),
    "port": os.getenv("POSTGRES_PORT"),
}


def get_connection():
    """Create a fresh database connection."""
    return psycopg2.connect(**DB_CONFIG)


def _init_db():
    """Ensure the jobs table exists (runs once at import time)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY,
            title TEXT,
            company TEXT,
            description TEXT,
            link TEXT UNIQUE,
            score INT,
            matching_skills TEXT,
            missing_skills TEXT,
            summary TEXT,
            query TEXT,
            status TEXT DEFAULT 'not applied',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        conn.commit()
    finally:
        conn.close()
        
def _init_outreach_tables():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
                    CREATE TABLE IF NOT EXISTS outreach_tasks(
                        id            TEXT PRIMARY KEY,
                        job_link      TEXT NOT NULL,
                        company       TEXT NOT NULL,
                        job_title     TEXT NOT NULL,
                        action_type   TEXT,
                        generated_message TEXT,
                        status        TEXT DEFAULT 'pending',    -- pending | accepted | rejected | messaged
                        attempts   INT DEFAULT 0,
                        result      TEXT,
                        created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        executed_at     TIMESTAMP
                        );
                        
                    
                    """)
        
        cur.execute("""
                    CREATE TABLE IF NOT EXISTS linkedin_outreach_log(
                        id             TEXT PRIMARY KEY,
                        task_id        TEXT REFERENCES outreach_tasks(id) on DELETE SET NULL,
                        job_link       TEXT,
                        company        TEXT,
                        profile_url    TEXT,
                        name           TEXT,
                        headline       TEXT,
                        action_type    TEXT,
                        status         TEXT DEFAULT 'pending',
                        connection_note TEXT,
                        referral_msg    TEXT,
                        reason_skipped  TEXT,
                        created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at      TIMESTAMP
                    );
                    
                    """)
        # tracks which job+person combos have been processed
        cur.execute("""
                    
                    CREATE TABLE IF NOT EXISTS linkedin_daily_limits(
                        date        DATE PRIMARY KEY,
                        connections_sent  INT DEFAULT 0,
                        messages_sent  INT DEFAULT 0
                    );
                    
                    
                    
                    """)
        
        cur.execute("""
                    CREATE TABLE IF NOT EXISTS notifications(
                        id     TEXT PRIMARY KEY,
                        type   TEXT NOT NULL,
                        title  TEXT NOT NULL,
                        body   TEXT,
                        metadata JSONB DEFAULT '{}',
                        is_read BOOLEAN DEFAULT FALSE,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                    
                    """)
        
        cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(is_read,created_at DESC);
                    
                    """)
        conn.commit()
    finally:
        conn.close()
        
def delete_expired_jobs():
    """Delete jobs that are older than 3 months."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM jobs WHERE created_at < NOW() - INTERVAL '3 months';")
        deleted_count = cur.rowcount
        conn.commit()
        if deleted_count > 0:
            print(f"[Database Cleanup] Automatically deleted {deleted_count} expired jobs (> 3 months old).")
    except Exception as e:
        conn.rollback()
        print(f"[Database Cleanup] Failed to delete expired jobs: {e}")
    finally:
        conn.close()
        
def _init_apply_tables():
    conn = get_connection()
    try:
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS job_applications (
                id           TEXT PRIMARY KEY,
                job_link     TEXT NOT NULL,
                ats_type     TEXT,
                status       TEXT DEFAULT 'queued',
                resume_path  TEXT,
                cover_letter TEXT,
                applied_at   TIMESTAMP,
                error        TEXT,
                attempts     INT DEFAULT 0,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at   TIMESTAMP
            );
        """)

        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_job_applications_link
            ON job_applications(job_link);
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS ats_accounts (
                id           TEXT PRIMARY KEY,
                platform     TEXT UNIQUE NOT NULL,
                email        TEXT,
                password_enc TEXT,
                extra_data   JSONB DEFAULT '{}',
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at   TIMESTAMP
            );
        """)
        
        cur.execute("""
    CREATE TABLE IF NOT EXISTS apply_run_log (
        id        SERIAL PRIMARY KEY,
        run_at    TIMESTAMP DEFAULT NOW(),
        total     INT DEFAULT 0,
        submitted INT DEFAULT 0,
        failed    INT DEFAULT 0,
        skipped   INT DEFAULT 0
    );
""")


        conn.commit()
    finally:
        conn.close()



def _init_cache_table():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS scraped_jobs_cache (
                link             TEXT PRIMARY KEY,
                title            TEXT,
                company          TEXT,
                platform         TEXT,
                match_score      INT,
                match_result     JSONB,
                cheap_filtered   BOOLEAN DEFAULT FALSE,
                below_threshold  BOOLEAN DEFAULT FALSE,
                scraped_at       TIMESTAMP DEFAULT NOW()
            );
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_sjc_scraped_at
            ON scraped_jobs_cache(scraped_at);
        """)
        conn.commit()
    finally:
        conn.close()


def _migrate_jobs_columns():
    """Add columns that were not in the original CREATE TABLE."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        for col, definition in [
            ("apply_url",  "TEXT"),
            ("easy_apply", "BOOLEAN DEFAULT TRUE"),
            ("platform",   "TEXT"),
        ]:
            try:
                cur.execute(f"ALTER TABLE jobs ADD COLUMN IF NOT EXISTS {col} {definition};")
            except Exception:
                conn.rollback()
        conn.commit()
    finally:
        conn.close()


_init_db()
_init_outreach_tables()
_init_apply_tables()
_init_cache_table()
_migrate_jobs_columns()



