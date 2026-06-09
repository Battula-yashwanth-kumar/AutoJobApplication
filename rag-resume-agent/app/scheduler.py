import asyncio
from apscheduler.schedulers.background import BackgroundScheduler
from app.services.job_pipeline import run_pipeline
from app.services.email_service import sync_job_status
from app.db import delete_expired_jobs


def _run_linkedin_worker():
    from app.workers.linkedin_worker import run_worker
    asyncio.run(run_worker())


def _run_application_worker():
    """Wrapper so APScheduler (sync) can call the async application worker."""
    from app.workers.application_worker import run_worker
    asyncio.run(run_worker())


def start_scheduler():
    scheduler = BackgroundScheduler()

    # DB cleanup — daily
    scheduler.add_job(delete_expired_jobs,      "interval", hours=24)

    # Job fetch + match pipeline — every 3h
    scheduler.add_job(run_pipeline,             "interval", hours=3)

    # Application worker — every 2h, offset 30min so it runs after new jobs land
    # e.g. pipeline runs at 00:00, 03:00, 06:00
    #      apply worker  runs at 00:30, 02:30, 04:30
    scheduler.add_job(
        _run_application_worker,
        "interval",
        hours=2,
        id="application_worker",
        start_date="2024-01-01 00:30:00",
    )

    # LinkedIn outreach worker — every 3h
    scheduler.add_job(
        _run_linkedin_worker,
        "interval",
        hours=3,
        id="linkedin_worker",
    )

    # Email sync — every 12h
    scheduler.add_job(
        sync_job_status,
        "interval",
        hours=12,
        start_date="2024-01-01 00:10:00",
    )

    scheduler.start()
