"""
Structured per-job event log — written to data/logs/jobs.jsonl
Each line is a JSON object so you can grep / analyze without parsing freeform text.

Usage:
    from app.utils.job_logger import log_job_event
    log_job_event("pipeline", "matched", job, score=88, ats="linkedin")
    log_job_event("worker",   "skipped", job, reason="no handler for ats:foundit")
    log_job_event("worker",   "submitted", job)
"""

import json
import os
from datetime import datetime
from pathlib import Path

_LOG_DIR  = Path("data/logs")
_LOG_FILE = _LOG_DIR / "jobs.jsonl"


def log_job_event(
    source:  str,       # "pipeline" | "worker" | "linkedin" | ...
    event:   str,       # "scraped" | "cheap_filtered" | "below_threshold" |
                        # "matched" | "queued" | "skip_detect" |
                        # "submitted" | "failed" | "skipped" | "backfilled"
    job:     dict,
    **extra,            # any additional k=v pairs (score, reason, ats, ...)
):
    """Append one structured line to data/logs/jobs.jsonl — never raises."""
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        record = {
            "ts":      datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source":  source,
            "event":   event,
            "title":   (job.get("title") or "")[:80],
            "company": (job.get("company") or "")[:40],
            "link":    (job.get("link") or "")[:120],
            "platform": job.get("platform", ""),
            **{k: v for k, v in extra.items() if v is not None},
        }
        with open(_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
    except Exception:
        pass    # logging must never crash the main flow
