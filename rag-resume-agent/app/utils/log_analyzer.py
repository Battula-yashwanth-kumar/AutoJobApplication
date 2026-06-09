import json
import re
from pathlib import Path
from collections import defaultdict, Counter

from app.utils.app_logger import get_log_path

_JOBS_LOG = Path("data/logs/jobs.jsonl")


def summarize_job_events(last_n: int = 500) -> dict:
    """
    Read data/logs/jobs.jsonl and return a summary dict:
    {
      "total": int,
      "by_event": {"matched": n, "queued": n, "submitted": n, ...},
      "by_ats":   {"linkedin": n, "naukri": n, ...},
      "skip_reasons": [("reason", count), ...]
    }
    """
    if not _JOBS_LOG.exists():
        return {}

    records = []
    try:
        with open(_JOBS_LOG, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        for line in lines[-last_n:]:
            try:
                records.append(json.loads(line))
            except Exception:
                pass
    except OSError:
        return {}

    by_event   = Counter(r["event"]  for r in records)
    by_ats     = Counter(r.get("ats", "") for r in records if r.get("ats"))
    skip_reasons = Counter(
        r.get("reason", "")[:80]
        for r in records
        if r["event"] in ("auto_apply_skipped", "skipped", "failed") and r.get("reason")
    )

    return {
        "total":        len(records),
        "by_event":     dict(by_event.most_common()),
        "by_ats":       dict(by_ats.most_common()),
        "skip_reasons": skip_reasons.most_common(10),
    }

# Patterns: (compiled_regex, failure_category, source_group_index_or_None)
_PATTERNS = [
    (re.compile(r"\[(\w+(?:Scraper|Worker|Agent|Handler)?)\].*(?:failed|error|exception|could not|timed? ?out)", re.I), "error"),
    (re.compile(r"\[(\w+)\].*(?:Login failed|Could not log in|No credentials)", re.I), "login_failed"),
    (re.compile(r"\[(\w+)\].*(?:Scraper|scraping).*(?:failed|error|no jobs|exception)", re.I), "scraper_failed"),
    (re.compile(r"\[(\w+)\].*(?:Apply|apply).*(?:failed|error|exception|False)", re.I), "apply_failed"),
    (re.compile(r"Traceback \(most recent call last\)", re.I), "exception"),
    (re.compile(r"(?:ImportError|AttributeError|TypeError|ValueError|KeyError|ConnectionError):", re.I), "exception"),
]

# Lines to skip (noisy false positives)
_SKIP_PATTERNS = [
    re.compile(r"failed=0"),          # summary line where failed count is 0
    re.compile(r"'failed'\s*\]"),     # status check strings
]


def _should_skip(line: str) -> bool:
    return any(p.search(line) for p in _SKIP_PATTERNS)


def analyze_recent_logs(lines: int = 300) -> list[dict]:
    """
    Read the last N lines of the log file and extract failure entries.
    Returns list of {line, category, source}.
    """
    log_path = get_log_path()
    if not log_path.exists():
        return []

    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
    except OSError:
        return []

    recent = all_lines[-lines:]
    failures: list[dict] = []
    seen: set[str] = set()

    for line in recent:
        line = line.strip()
        if not line or _should_skip(line):
            continue
        for pattern, category in _PATTERNS:
            m = pattern.search(line)
            if m:
                source = m.group(1) if m.lastindex and m.lastindex >= 1 else "unknown"
                key = f"{source}:{line[:80]}"
                if key not in seen:
                    seen.add(key)
                    failures.append({"line": line[:200], "category": category, "source": source})
                break

    return failures


def notify_failures(failures: list[dict]) -> int:
    """
    Group failures by source, push one notification per source.
    Returns count of notifications created.
    """
    if not failures:
        return 0

    try:
        from app.services.notification_service import create_notification, NotifType
    except Exception:
        return 0

    # Group by source
    by_source: dict[str, list[dict]] = defaultdict(list)
    for f in failures:
        by_source[f["source"]].append(f)

    count = 0
    for source, errs in by_source.items():
        categories = {e["category"] for e in errs}

        if "scraper_failed" in categories:
            ntype = NotifType.SCRAPER_FAILED
        elif "apply_failed" in categories:
            ntype = NotifType.APPLY_FAILED
        elif "login_failed" in categories:
            ntype = NotifType.SCRIPT_ERROR
        else:
            ntype = NotifType.SCRIPT_ERROR

        body = f"{source}: {len(errs)} issue(s) — {errs[0]['line'][:100]}"
        try:
            create_notification(
                type=ntype,
                body=body,
                metadata={
                    "source":    source,
                    "count":     len(errs),
                    "samples":   [e["line"][:150] for e in errs[:3]],
                    "log_file":  str(get_log_path()),
                },
            )
            count += 1
        except Exception:
            pass

    return count


def run_analysis_and_notify(scan_lines: int = 300) -> int:
    """Convenience: analyze + notify in one call. Returns # notifications sent."""
    failures = analyze_recent_logs(scan_lines)
    return notify_failures(failures)
