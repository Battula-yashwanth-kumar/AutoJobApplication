# Pulls from the job_applications queue, routes each job to the correct
# ATS handler, and records results in the DB.
#
# Run modes:
#   Scheduled  — APScheduler calls run_worker() every 2 hours
#   Manual     — python -m app.workers.application_worker
#   Dry run    — DRY_RUN=true python -m app.workers.application_worker
#
# Safety limits (all tunable via .env):
#   MAX_APPLIES_PER_RUN  — max jobs per invocation      (default 5)
#   MAX_APPLIES_PER_DAY  — hard daily cap across all runs (default 20)
#   MIN_DELAY_BETWEEN_S  — min seconds between applies   (default 30)
#   MAX_DELAY_BETWEEN_S  — max seconds between applies   (default 90)

import asyncio
import importlib
import os
import random
from datetime import date, datetime

from app.apply.handler_registry import HANDLER_MAP
from app.apply.queue import mark_failed, mark_skipped
from app.db import get_connection
from app.utils.job_logger import log_job_event

# ── Config ────────────────────────────────────────────────────────────────────
MAX_APPLIES_PER_RUN = int(os.getenv("MAX_APPLIES_PER_RUN",  "5"))
MAX_APPLIES_PER_DAY = int(os.getenv("MAX_APPLIES_PER_DAY",  "20"))
MIN_DELAY_BETWEEN_S = int(os.getenv("MIN_DELAY_BETWEEN_S",  "30"))
MAX_DELAY_BETWEEN_S = int(os.getenv("MAX_DELAY_BETWEEN_S",  "90"))
DRY_RUN             = os.getenv("DRY_RUN", "false").lower() == "true"


# ── DB helpers (private to this module) ───────────────────────────────────────

def _applied_today() -> int:
    """How many jobs were successfully submitted today."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT COUNT(*) FROM job_applications
            WHERE status = 'submitted'
              AND applied_at::date = %s
        """, (date.today(),))
        return cur.fetchone()[0]
    finally:
        conn.close()


def _get_pending(max_items: int) -> list[dict]:
    """
    Returns queued/failed applications joined with full job details.
    Sorted: highest-score jobs first, then oldest-queued first within same score.
    Skips jobs marked in_progress (another run is handling them).
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                a.id          AS app_id,
                a.job_link    AS link,
                a.ats_type,
                a.status,
                a.attempts,
                j.title,
                j.company,
                j.description,
                j.score,
                j.query
            FROM job_applications a
            LEFT JOIN jobs j ON j.link = a.job_link
            WHERE a.status IN ('queued', 'failed')
              AND a.attempts < 3
            ORDER BY COALESCE(j.score, 0) DESC, a.created_at ASC
            LIMIT %s
        """, (max_items,))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def _mark_in_progress(job_link: str):
    """
    Mark a job as in_progress before launching the handler.
    Prevents parallel worker runs from double-applying to the same job.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE job_applications SET status = 'in_progress', updated_at = NOW() "
            "WHERE job_link = %s AND status IN ('queued', 'failed')",
            (job_link,)
        )
        conn.commit()
    finally:
        conn.close()


def _backfill_queue():
    """
    Enqueue any matched jobs (status='not applied') that never made it into
    job_applications — this fixes jobs matched before the pipeline enqueue bug was fixed.
    Safe to call every run: enqueue_job() is idempotent (skips if already exists).
    """
    from app.apply.queue import enqueue_job
    from app.apply.ats_detector import detect_ats

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT j.link, COALESCE(j.apply_url, j.link)
            FROM jobs j
            WHERE j.status = 'not applied'
            AND NOT EXISTS (
                SELECT 1 FROM job_applications a WHERE a.job_link = j.link
            )
            ORDER BY j.score DESC
        """)
        rows = cur.fetchall()
    finally:
        conn.close()

    if not rows:
        return

    for link, apply_url in rows:
        ats = detect_ats(apply_url or link)
        enqueue_job(link, ats)
        log_job_event("worker", "backfilled", {"link": link, "title": "", "company": "", "platform": ""}, ats=ats)

    print(f"[AppWorker] Backfill: enqueued {len(rows)} previously unqueued matched jobs")


def _reset_in_progress():
    """
    Resets ALL in_progress → failed if the worker crashed mid-apply.
    Called at startup to clean up stale in_progress records.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            UPDATE job_applications
            SET status     = 'failed',
                error      = 'worker_crash: reset from in_progress on startup',
                updated_at = NOW()
            WHERE status = 'in_progress'
        """)
        conn.commit()
        count = cur.rowcount
        if count:
            print(f"[AppWorker] Reset {count} stale in_progress records → failed")
    finally:
        conn.close()


def _load_handler(handler_path: str):
    """
    Dynamically imports and instantiates a handler class.
    Returns None on ImportError so the worker can skip and continue.
    """
    try:
        module_path, class_name = handler_path.rsplit(".", 1)
        module = importlib.import_module(module_path)
        return getattr(module, class_name)()
    except (ImportError, AttributeError, ModuleNotFoundError) as e:
        print(f"[AppWorker] Could not load handler '{handler_path}': {e}")
        return None


# ── Notifications ─────────────────────────────────────────────────────────────

def _notify(job: dict, status: str, detail: str = ""):
    try:
        from app.services.notification_service import create_notification, NotifType
        if status == "submitted":
            body = f"Applied to {job.get('title')} at {job.get('company')}"
        elif status == "failed":
            body = f"Failed to apply: {job.get('title')} at {job.get('company')}"
            if detail:
                body += f" — {detail[:80]}"
        else:
            body = f"Skipped: {job.get('title')} at {job.get('company')} ({detail})"

        create_notification(
            type=NotifType.JOB_MATCHED,
            body=body,
            metadata={
                "job_link": job.get("link"),
                "company":  job.get("company"),
                "title":    job.get("title"),
                "ats_type": job.get("ats_type"),
                "status":   status,
            },
        )
    except Exception:
        pass    # notifications are best-effort


# ── Run summary ───────────────────────────────────────────────────────────────

def _log_run_summary(submitted: int, failed: int, skipped: int, total: int):
    """Persist a run summary row for the dashboard (future: /api/apply/runs)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO apply_run_log
                    (run_at, total, submitted, failed, skipped)
                VALUES (NOW(), %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
            """, (total, submitted, failed, skipped))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass    # table may not exist yet — non-fatal


# ── Main worker ───────────────────────────────────────────────────────────────

async def run_worker():
    """
    Main entry point — called by APScheduler and the manual CLI.

    Lifecycle per job:
      queued/failed
        → in_progress   (prevents duplicate applies across parallel runs)
        → submitted     (handler.run() returned True → mark_submitted already called by handler)
           OR
        → failed        (handler returned False or raised)
           OR
        → skipped       (no handler for this ATS type)
    """
    print(
        f"\n[AppWorker] {'=' * 50}\n"
        f"[AppWorker] Starting at {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        f"{'  (DRY RUN)' if DRY_RUN else ''}"
    )

    # Clean up any stale in_progress records from a previous crash
    _reset_in_progress()

    # Enqueue any matched jobs that never made it into job_applications
    _backfill_queue()

    # ── Daily cap check ───────────────────────────────────────────────────────
    applied_today = _applied_today()
    if applied_today >= MAX_APPLIES_PER_DAY:
        print(
            f"[AppWorker] Daily limit reached "
            f"({applied_today}/{MAX_APPLIES_PER_DAY}) — stopping"
        )
        return

    remaining_today = MAX_APPLIES_PER_DAY - applied_today
    batch_size      = min(MAX_APPLIES_PER_RUN, remaining_today)

    # ── Fetch queue ───────────────────────────────────────────────────────────
    pending = _get_pending(batch_size)
    print(
        f"[AppWorker] Queue: {len(pending)} jobs | "
        f"Today: {applied_today}/{MAX_APPLIES_PER_DAY} applied"
    )

    if not pending:
        print("[AppWorker] Queue empty — nothing to do")
        return

    submitted = failed = skipped = 0

    for job in pending:
        link    = job.get("link", "")
        ats     = job.get("ats_type") or "generic"
        title   = job.get("title")   or "Unknown title"
        company = job.get("company") or "Unknown company"

        print(f"\n[AppWorker] → {title} @ {company}  [{ats}]  (score={job.get('score', '?')})")

        # ── Dry run ───────────────────────────────────────────────────────────
        if DRY_RUN:
            handler_path = HANDLER_MAP.get(ats, "NO HANDLER")
            print(f"[AppWorker] DRY RUN — would use: {handler_path}")
            continue

        # ── Route to handler ──────────────────────────────────────────────────
        handler_path = HANDLER_MAP.get(ats)

        if not handler_path:
            reason = f"no_handler_for_ats:{ats}"
            print(f"[AppWorker] No handler for '{ats}' — skipping")
            mark_skipped(link, reason)
            log_job_event("worker", "skipped", job, reason=reason)
            _notify(job, "skipped", reason)
            skipped += 1
            continue

        handler = _load_handler(handler_path)
        if handler is None:
            reason = f"handler_import_failed:{handler_path}"
            mark_failed(link, reason)
            _notify(job, "failed", reason)
            failed += 1
            continue

        # ── Apply ─────────────────────────────────────────────────────────────
        _mark_in_progress(link)

        try:
            print(f"[AppWorker] Running {handler.__class__.__name__}")
            success = await handler.run(job)

            if success:
                submitted += 1
                log_job_event("worker", "submitted", job, ats=ats)
                _notify(job, "submitted")
                print(f"[AppWorker] ✓ Submitted: {title}")
            else:
                failed += 1
                log_job_event("worker", "failed", job, ats=ats, reason="handler returned False")
                _notify(job, "failed", "handler returned False")
                print(f"[AppWorker] ✗ Failed: {title}")

        except Exception as e:
            error_msg = str(e)[:200]
            print(f"[AppWorker] ✗ Exception on {title}: {error_msg}")
            mark_failed(link, error_msg)
            log_job_event("worker", "failed", job, ats=ats, reason=error_msg)
            _notify(job, "failed", error_msg)
            failed += 1

        # ── Human-like delay between applies ──────────────────────────────────
        delay = random.uniform(MIN_DELAY_BETWEEN_S, MAX_DELAY_BETWEEN_S)
        print(f"[AppWorker] Waiting {delay:.0f}s before next...")
        await asyncio.sleep(delay)

    # ── Summary ───────────────────────────────────────────────────────────────
    total = submitted + failed + skipped
    print(
        f"\n[AppWorker] Run complete — "
        f"submitted={submitted}  failed={failed}  skipped={skipped}  "
        f"total_today={applied_today + submitted}/{MAX_APPLIES_PER_DAY}"
    )
    _log_run_summary(submitted, failed, skipped, total)



async def run_worker_for_platform(platform: str, limit: int = 50) -> dict:
    """
    Filtered worker — processes only jobs with ats_type = platform.
    Used by the Apply Control panel manual triggers.
    """
    _reset_in_progress()

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                a.id AS app_id, a.job_link AS link, a.ats_type, a.status, a.attempts,
                j.title, j.company, j.description, j.score, j.query
            FROM job_applications a
            LEFT JOIN jobs j ON j.link = a.job_link
            WHERE a.status IN ('queued', 'failed')
              AND a.ats_type = %s
              AND a.attempts < 3
            ORDER BY COALESCE(j.score, 0) DESC, a.created_at ASC
            LIMIT %s
        """, (platform, limit))
        cols = [c[0] for c in cur.description]
        pending = [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()

    if not pending:
        print(f"[AppWorker] No queued jobs for platform: {platform}")
        return {"applied": 0, "skipped": 0, "failed": 0, "total": 0}

    print(f"[AppWorker] Platform={platform}: {len(pending)} jobs")
    submitted = failed = skipped = 0

    for job in pending:
        link = job.get("link", "")
        ats  = job.get("ats_type") or platform

        handler_path = HANDLER_MAP.get(ats)
        if not handler_path:
            mark_skipped(link, f"no_handler_for_ats:{ats}")
            skipped += 1
            continue

        handler = _load_handler(handler_path)
        if handler is None:
            mark_failed(link, f"handler_import_failed:{handler_path}")
            failed += 1
            continue

        _mark_in_progress(link)
        try:
            success = await handler.run(job)
            if success:
                submitted += 1
            else:
                failed += 1
        except Exception as e:
            mark_failed(link, str(e)[:200])
            failed += 1

        delay = random.uniform(MIN_DELAY_BETWEEN_S, MAX_DELAY_BETWEEN_S)
        await asyncio.sleep(delay)

    return {"applied": submitted, "skipped": skipped, "failed": failed, "total": len(pending)}


# ── Manual trigger ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    asyncio.run(run_worker())
