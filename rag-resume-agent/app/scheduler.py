from apscheduler.schedulers.background import BackgroundScheduler
from app.services.job_pipeline import run_pipeline
from app.services.email_service import sync_job_status
from app.db import delete_expired_jobs

def start_scheduler():
    scheduler = BackgroundScheduler()
    # Runs the cleanup every 24 hours
    scheduler.add_job(delete_expired_jobs, "interval", hours=24) 
    
    scheduler.add_job(run_pipeline,"interval",hours=12)
    scheduler.add_job(sync_job_status,"interval",hours=12,start_date='2024-01-01 00:10:00')
    scheduler.start()