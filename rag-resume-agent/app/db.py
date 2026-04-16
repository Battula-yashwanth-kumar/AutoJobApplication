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


_init_db()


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