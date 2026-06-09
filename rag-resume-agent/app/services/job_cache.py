"""
Job scrape cache — avoids repeat LLM calls for jobs already seen.

Flow:
  1. load_cache()      — called once at pipeline start; pulls DB → memory
  2. get_cached(link)  — O(1) lookup per job
  3. mark_*(...)       — records outcome for new/updated jobs
  4. flush_to_db()     — writes dirty entries to DB in background thread
  5. delete_expired()  — purges entries older than 15 days
"""

import json
import threading
from datetime import datetime

_cache: dict[str, dict] = {}   # link → entry
_dirty: list[dict]       = []   # new/updated entries awaiting flush
_lock                    = threading.Lock()

EXPIRY_DAYS = 15


# ── Load ──────────────────────────────────────────────────────────────────────

def load_cache() -> None:
    global _cache, _dirty
    from app.db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT link, title, company, platform,
                   match_score, match_result, cheap_filtered, below_threshold, scraped_at
            FROM scraped_jobs_cache
            WHERE scraped_at > NOW() - INTERVAL '{EXPIRY_DAYS} days'
        """)
        cols  = [c[0] for c in cur.description]
        rows  = cur.fetchall()
        with _lock:
            _cache = {}
            _dirty = []
            for row in rows:
                entry = dict(zip(cols, row))
                # psycopg2 returns JSONB as dict already
                if entry.get("match_result") and isinstance(entry["match_result"], str):
                    try:
                        entry["match_result"] = json.loads(entry["match_result"])
                    except Exception:
                        entry["match_result"] = None
                _cache[entry["link"]] = entry
        print(f"[Cache] Loaded {len(_cache)} entries from DB "
              f"({sum(1 for e in _cache.values() if e.get('cheap_filtered'))} cheap-filtered, "
              f"{sum(1 for e in _cache.values() if e.get('below_threshold'))} below-threshold, "
              f"{sum(1 for e in _cache.values() if e.get('match_score') is not None and not e.get('below_threshold') and not e.get('cheap_filtered'))} matched)")
    except Exception as e:
        print(f"[Cache] Load failed: {e}")
        with _lock:
            _cache = {}
            _dirty = []
    finally:
        conn.close()


# ── Lookup ────────────────────────────────────────────────────────────────────

def get_cached(link: str) -> dict | None:
    return _cache.get(link)


# ── Mark outcomes ─────────────────────────────────────────────────────────────

def _mark(link: str, job: dict, **flags) -> None:
    entry = {
        "link":            link,
        "title":           (job.get("title") or "")[:200],
        "company":         (job.get("company") or "")[:200],
        "platform":        job.get("platform", ""),
        "match_score":     flags.get("match_score"),
        "match_result":    flags.get("match_result"),
        "cheap_filtered":  flags.get("cheap_filtered", False),
        "below_threshold": flags.get("below_threshold", False),
        "scraped_at":      datetime.now(),
    }
    with _lock:
        _cache[link] = entry
        _dirty.append(entry)


def mark_cheap_filtered(link: str, job: dict) -> None:
    _mark(link, job, cheap_filtered=True)


def mark_below_threshold(link: str, job: dict, score: int, result: dict) -> None:
    _mark(link, job, below_threshold=True, match_score=score, match_result=result)


def mark_matched(link: str, job: dict, score: int, result: dict) -> None:
    _mark(link, job, match_score=score, match_result=result)


# ── Flush ─────────────────────────────────────────────────────────────────────

def flush_to_db() -> None:
    with _lock:
        if not _dirty:
            return
        to_save = list(_dirty)
        _dirty.clear()

    from app.db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        for e in to_save:
            cur.execute("""
                INSERT INTO scraped_jobs_cache
                    (link, title, company, platform,
                     match_score, match_result, cheap_filtered, below_threshold, scraped_at)
                VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                ON CONFLICT (link) DO UPDATE SET
                    match_score      = EXCLUDED.match_score,
                    match_result     = EXCLUDED.match_result,
                    cheap_filtered   = EXCLUDED.cheap_filtered,
                    below_threshold  = EXCLUDED.below_threshold,
                    scraped_at       = EXCLUDED.scraped_at
            """, (
                e["link"], e["title"], e["company"], e["platform"],
                e["match_score"],
                json.dumps(e["match_result"]) if e["match_result"] else None,
                e["cheap_filtered"], e["below_threshold"],
                e["scraped_at"],
            ))
        conn.commit()
        print(f"[Cache] Flushed {len(to_save)} entries to DB")
    except Exception as ex:
        print(f"[Cache] Flush failed: {ex}")
        conn.rollback()
    finally:
        conn.close()


def flush_to_db_background() -> None:
    threading.Thread(target=flush_to_db, daemon=True, name="cache-flush").start()


# ── Expire ────────────────────────────────────────────────────────────────────

def delete_expired() -> None:
    from app.db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(f"""
            DELETE FROM scraped_jobs_cache
            WHERE scraped_at < NOW() - INTERVAL '{EXPIRY_DAYS} days'
        """)
        deleted = cur.rowcount
        conn.commit()
        if deleted:
            print(f"[Cache] Purged {deleted} expired entries (>{EXPIRY_DAYS} days old)")
    except Exception as e:
        print(f"[Cache] Expiry purge failed: {e}")
        conn.rollback()
    finally:
        conn.close()
