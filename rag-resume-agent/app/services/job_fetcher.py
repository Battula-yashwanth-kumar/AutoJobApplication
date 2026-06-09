# job_fetcher.py — bridges job_pipeline.py to the multi-platform scraper registry
import asyncio
import os
from app.scrapers.registry import run_all_scrapers


def fetch_jobs(queries=None, locations=None) -> list[dict]:
    """
    Drop-in replacement for the old Apify-only fetch_jobs().
    Runs all 19 scrapers concurrently and returns deduplicated job dicts.
    job_pipeline.py calls this unchanged — no edits needed there.
    """
    if not queries:
        queries = [q.strip() for q in os.getenv("JOB_QUERIES", "").split(",") if q.strip()]
    if not locations:
        locations = [os.getenv("JOB_LOCATION", "India")]

    return asyncio.run(run_all_scrapers(queries, locations))
