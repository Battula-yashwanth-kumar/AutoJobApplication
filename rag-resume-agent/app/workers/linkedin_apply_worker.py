"""
LinkedIn Easy Apply — one-session worker.

Opens browser ONCE, logs in ONCE (handles mobile 2FA wait), then processes
ALL queued LinkedIn Easy Apply jobs sequentially in the same browser session.
Closes browser after all jobs are done.

Triggered by: POST /api/apply/trigger/linkedin
"""

import asyncio
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../../"))

from playwright.async_api import async_playwright

from app.db import get_connection
from app.linkedin.browser import get_browser_context, ensure_logged_in
from app.apply.handlers.linkedin_easy_apply import LinkedInEasyApplyHandler
from app.apply.queue import mark_submitted, mark_failed, mark_skipped


def _fetch_queued_linkedin_jobs(limit: int = 50) -> list[dict]:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT ja.job_link, j.title, j.company, j.description, j.score
            FROM job_applications ja
            LEFT JOIN jobs j ON j.link = ja.job_link
            WHERE ja.status IN ('queued', 'failed')
              AND ja.ats_type = 'linkedin'
              AND ja.attempts < 3
            ORDER BY COALESCE(j.score, 0) DESC, ja.created_at ASC
            LIMIT %s
        """, (limit,))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def _mark_in_progress(job_link: str):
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


def _reclassify_as_external(job_link: str):
    """Stamp ats_type='linkedin_external' so this job never re-enters the Easy Apply worker."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE job_applications SET ats_type = 'linkedin_external' WHERE job_link = %s",
            (job_link,)
        )
        conn.commit()
    finally:
        conn.close()


async def run_linkedin_apply_worker(limit: int = 50) -> dict:
    """
    One-session LinkedIn Easy Apply worker.
    Returns: {"applied": n, "skipped": n, "failed": n, "total": n}
    """
    jobs = _fetch_queued_linkedin_jobs(limit=limit)
    if not jobs:
        print("[LinkedInApply] No queued LinkedIn Easy Apply jobs.")
        return {"applied": 0, "skipped": 0, "failed": 0, "total": 0}

    print(f"[LinkedInApply] {len(jobs)} jobs queued — opening browser once...")
    stats = {"applied": 0, "skipped": 0, "failed": 0, "total": len(jobs)}
    handler = LinkedInEasyApplyHandler()

    async with async_playwright() as pw:
        context = await get_browser_context(pw)
        page = await ensure_logged_in(context)

        for job_row in jobs:
            job = {
                "link":        job_row.get("job_link") or job_row.get("link", ""),
                "title":       job_row.get("title")    or "Unknown",
                "company":     job_row.get("company")  or "Unknown",
                "description": job_row.get("description") or "",
            }
            print(f"\n[LinkedInApply] {job['title']} @ {job['company']}")

            # Reset per-job handler state
            handler._is_manual_apply = False
            handler._last_cover_letter = None

            _mark_in_progress(job["link"])

            try:
                success = await handler._easy_apply_flow(page, job)

                if success:
                    mark_submitted(
                        job["link"],
                        cover_letter=handler._last_cover_letter,
                        resume_path=handler._get_resume_path(),
                    )
                    stats["applied"] += 1
                    print(f"[LinkedInApply] Applied: {job['title']}")

                elif getattr(handler, "_is_expired", False):
                    mark_skipped(job["link"], "job_posting_expired")
                    stats["skipped"] += 1
                    print(f"[LinkedInApply] Skipped (expired posting): {job['title']}")

                elif getattr(handler, "_external_ats", ""):
                    # Re-queued as correct ATS type — the ATS worker will handle it
                    stats["skipped"] += 1
                    print(f"[LinkedInApply] Re-queued as {handler._external_ats}: {job['title']}")

                elif handler._is_manual_apply:
                    _reclassify_as_external(job["link"])
                    mark_skipped(job["link"], "no_easy_apply_button")
                    stats["skipped"] += 1
                    print(f"[LinkedInApply] Skipped (no Easy Apply): {job['title']}")

                else:
                    mark_failed(job["link"], "easy_apply_flow_returned_false")
                    stats["failed"] += 1
                    print(f"[LinkedInApply] Failed: {job['title']}")

            except Exception as e:
                error = str(e)[:200]
                mark_failed(job["link"], error)
                stats["failed"] += 1
                print(f"[LinkedInApply] Error on {job['title']}: {error}")

            # Brief human-like pause between jobs
            await asyncio.sleep(3)

        await context.close()

    print(
        f"\n[LinkedInApply] Done. "
        f"applied={stats['applied']}  skipped={stats['skipped']}  failed={stats['failed']}"
    )
    return stats


if __name__ == "__main__":
    asyncio.run(run_linkedin_apply_worker())
