import uuid
import json
import os
import re

import httpx

from app.services.job_fetcher import fetch_jobs
from app.services.job_service import job_exists, save_job
from app.rag.job_matcher import match_job
from app.services.job_cache import (
    load_cache, get_cached, flush_to_db_background, delete_expired,
    mark_cheap_filtered, mark_below_threshold, mark_matched,
)
from app.utils.job_logger import log_job_event

_OUTREACH_AGENT_URL = os.getenv("OUTREACH_AGENT_URL", "http://localhost:5004")


# ── A2A Helper ────────────────────────────────────────────────────────────────

def _send_a2a(agent_url: str, payload: dict) -> dict:
    task_id = str(uuid.uuid4())
    try:
        r = httpx.post(
            f"{agent_url}/tasks/send",
            json={
                "id": task_id,
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": json.dumps(payload)}],
                },
            },
            timeout=60.0,
        )
        if r.status_code != 200:
            return {"error": r.text[:200]}
        result_text = r.json()["artifacts"][0]["parts"][0]["text"]
        try:
            return json.loads(result_text)
        except Exception:
            return {"raw": result_text}
    except httpx.ConnectError:
        return {"error": f"A2A agent at {agent_url} is offline"}
    except Exception as e:
        return {"error": str(e)[:150]}


def _send_to_outreach_agent(job: dict) -> None:
    payload = {
        "company":   job.get("company", ""),
        "job_title": job.get("title", ""),
        "job_link":  job.get("link", ""),
    }
    result = _send_a2a(_OUTREACH_AGENT_URL, payload)
    if "error" in result:
        print(f"[Pipeline] Outreach A2A failed for {job.get('company')}: {result['error']}")
    elif result.get("status") == "queued":
        n = result.get("tasks_created", 0)
        print(f"[Pipeline] Outreach A2A → queued {n} tasks for {result.get('company')}")
    else:
        print(f"[Pipeline] Outreach A2A response: {result}")


# ── Cheap Pre-Filter ──────────────────────────────────────────────────────────

# ── Guard 1: Experience level ──────────────────────────────────────────────────
# Candidate has ~2 yrs full-time. Target: jobs requiring ≤3 years.
# Senior/Lead/Principal titles imply 5+ years — reject immediately.

_SENIOR_TITLE_WORDS = {
    "senior", "sr.", "sr ", "lead ", "staff ", "principal", "architect",
    "manager", "director", "head of", "vp ", "vice president", "chief",
    "tech lead", "technical lead", "tech. lead", "expert ",
}

# Matches patterns like "5+ years", "minimum 5 years", "5-8 years experience"
_EXP_RE = re.compile(
    r'\b(\d+)\s*(?:\+|to\s*\d+)?\s*(?:\-\s*\d+)?\s*'
    r'(?:years?|yrs?)(?:\s*of)?(?:\s*(?:relevant|professional|work|total|hands.on))?\s*'
    r'(?:experience|exp\.?)',
    re.IGNORECASE,
)

def _experience_guard(title: str, text: str) -> bool:
    """
    Returns False (reject) when job explicitly requires > 3 years OR title is Senior/Lead+.
    Returns True (pass) otherwise.
    """
    tl = title.lower()

    # Title-based senior detection
    for word in _SENIOR_TITLE_WORDS:
        if word in tl:
            return False

    # Text-based experience extraction — take the highest explicit requirement
    years_found = [float(m) for m in _EXP_RE.findall(text)]
    if years_found:
        required = max(years_found)
        if required > 3.0:
            return False

    return True


# ── Guard 2: Role focus ────────────────────────────────────────────────────────
# Only allow: Full Stack, Backend, GenAI / AI Engineer, general SDE/SWE.
# Reject: pure frontend, mobile, QA, DevOps/Infra, data analyst, PM, etc.

_ALLOWED_TITLE_PATTERNS = [
    "full stack", "fullstack", "full-stack",
    "backend", "back end", "back-end",
    "software engineer", "software developer", "sde", "swe",
    "genai", "gen ai", "generative ai", "ai engineer", "ai developer",
    "llm engineer", "ml engineer", "machine learning engineer",
    "python developer", "python engineer",
    "java developer", "java engineer",
]

_BLOCKED_TITLE_PATTERNS = [
    # Pure frontend
    "frontend developer", "front end developer", "front-end developer",
    "ui developer", "ux developer", "react developer", "angular developer",
    "vue developer", "javascript developer",
    # Mobile
    "ios developer", "android developer", "mobile developer",
    "flutter developer", "react native developer", "swift developer",
    # QA / Testing
    "qa engineer", "qa automation", "quality assurance", "test engineer", "sdet",
    "automation tester", "automation engineer", "test analyst",
    # DevOps / Infra / Cloud
    "devops engineer", "site reliability", "sre ", "cloud engineer",
    "infrastructure engineer", "platform engineer", "network engineer",
    "system administrator", "sysadmin",
    # Data roles (non-ML)
    "data analyst", "data engineer", "bi developer", "business intelligence",
    "etl developer", "data warehouse",
    # Management / non-tech
    "product manager", "project manager", "scrum master", "program manager",
    "technical writer", "technical recruiter",
    # Accounting / finance / HR / sales / marketing
    "accountant", "finance", "hr ", "human resources", "sales",
    "marketing", "content writer", "graphic designer",
    # Node.js-primary backend
    "node.js developer", "nodejs developer", "node developer",
    "express developer", "nestjs developer",
]


def _role_guard(title: str) -> bool:
    """
    Returns False (reject) if the title clearly belongs to an out-of-scope role.
    Returns True (pass) if the title matches a target role OR is ambiguous.
    """
    tl = title.lower()

    # Hard reject — out-of-scope roles
    for pattern in _BLOCKED_TITLE_PATTERNS:
        if pattern in tl:
            return False

    # Explicit allow — confirmed target roles
    for pattern in _ALLOWED_TITLE_PATTERNS:
        if pattern in tl:
            return True

    # Ambiguous title (e.g. "Engineer", "Developer") — let LLM decide
    return True


# ── Guard 3: Node.js-primary rejection ────────────────────────────────────────
# Reject jobs where Node.js / Express / NestJS is the SOLE backend requirement
# and no Python / Java / Go / etc. alternative is offered.

_NODE_INDICATORS = ["node.js", "nodejs", "node backend", "express.js", "nestjs", "nest.js"]
_OTHER_BACKENDS  = [
    "python", "fastapi", "django", "flask",
    "java", "spring", "kotlin",
    "golang", "go ", " go,", "rust",
    ".net", "c#", "scala", "ruby", "php",
]


def _nodejsprimary_guard(title: str, text: str) -> bool:
    """
    Returns False (reject) if Node.js is the only backend tech in the description
    AND the title is a backend/full-stack/engineer role (not just 'Full Stack' with a JS frontend).
    Returns True (pass) otherwise.
    """
    tl = title.lower()
    has_node = any(kw in text for kw in _NODE_INDICATORS)
    if not has_node:
        return True   # No Node.js at all → pass

    # If Node.js is in the title as primary tech → reject
    if any(kw in tl for kw in ["node.js", "nodejs", "node developer", "node backend"]):
        return False

    # If description has Node but also another backend → pass (polyglot stack)
    if any(kw in text for kw in _OTHER_BACKENDS):
        return True

    # Node.js present, no other backend, and job is backend/full-stack → reject
    backend_role = any(kw in tl for kw in ["backend", "back end", "full stack", "fullstack", "engineer", "developer"])
    return not backend_role


# ── Main cheap filter ─────────────────────────────────────────────────────────

def cheap_filter(job: dict) -> bool:
    """
    Three-guard fast gate before sending to the LLM:
      1. Experience guard — rejects >3 yrs required or Senior/Lead titles
      2. Role guard      — rejects out-of-scope roles (frontend, mobile, QA, etc.)
      3. Node.js guard   — rejects jobs where Node.js is the sole backend requirement

    Candidate profile: ~2 years full-time experience.
    Target roles: Full Stack Developer, Backend Developer, GenAI Engineer.
    """
    title = job.get("title", "")
    text  = (title + " " + job.get("description", "")).lower()

    if not _experience_guard(title, text):
        return False   # too senior / too many years required

    if not _role_guard(title):
        return False   # wrong role type

    if not _nodejsprimary_guard(title, text):
        return False   # node.js-only backend stack

    # ── Keyword relevance gate (legacy) ──────────────────────────────────────
    # Ensure the description actually mentions SOME technical content.
    tech_signals = [
        "python", "fastapi", "django", "java", "spring", "react", "typescript",
        "javascript", "api", "microservice", "sql", "database", "docker",
        "aws", "gcp", "azure", "llm", "genai", "langchain", "rag",
        "machine learning", "deep learning", "tensorflow", "pytorch",
        "golang", "go ", "rust", "kotlin", "scala", "c#", ".net",
        "full stack", "backend", "developer", "engineer",
    ]
    return any(sig in text for sig in tech_signals)


# ── Main Pipeline ─────────────────────────────────────────────────────────────

def run_pipeline():
    print("[Pipeline] Starting job fetch...")

    # ── 1. Load cache (DB → memory) and purge old entries ────────────────────
    load_cache()
    delete_expired()

    jobs      = fetch_jobs()
    threshold = int(os.getenv("MATCH_THRESHOLD", 70))

    stats = {
        "found":           len(jobs),
        "already_in_db":   0,
        "cache_skip":      0,
        "cheap_filtered":  0,
        "below_threshold": 0,
        "matched":         0,
        "queued":          0,
    }

    print(f"[Pipeline] {stats['found']} jobs fetched | threshold={threshold}")

    for job in jobs:
        link = job.get("link")
        if not link:
            continue

        # ── Already saved as a matched job ───────────────────────────────────
        if job_exists(link):
            stats["already_in_db"] += 1
            continue

        # ── Cache check — if we've seen this job before, skip entirely ──────────
        if get_cached(link):
            stats["cache_skip"] += 1
            continue

        # ── Cheap filter ──────────────────────────────────────────────────────
        if True:
            if not cheap_filter(job):
                mark_cheap_filtered(link, job)
                stats["cheap_filtered"] += 1
                log_job_event("pipeline", "cheap_filtered", job)
                print(f"[Pipeline] Cheap-filtered: {job.get('title')} @ {job.get('company')}")
                continue

            # ── LLM match ────────────────────────────────────────────────────
            result = match_job(job)
            if not result:
                continue

            score = int(result.get("score", 0))
            print(f"[Pipeline] Score {score:3d} | {job['title']} @ {job['company']}")

            if score < threshold:
                mark_below_threshold(link, job, score, result)
                stats["below_threshold"] += 1
                log_job_event("pipeline", "below_threshold", job, score=score, threshold=threshold)
                continue

            mark_matched(link, job, score, result)

        # ── Passes threshold ──────────────────────────────────────────────────
        stats["matched"] += 1
        log_job_event("pipeline", "matched", job, score=score)
        print(f"[Pipeline] MATCHED ({stats['matched']}): {job['title']} @ {job['company']} score={score}")

        # 1. Persist
        try:
            save_job({
                "id":              str(uuid.uuid4()),
                "title":           job["title"],
                "company":         job["company"],
                "description":     job["description"],
                "link":            link,
                "score":           score,
                "matching_skills": result.get("matching_skills", []),
                "missing_skills":  result.get("missing_skills", []),
                "summary":         result.get("summary", ""),
                "query":           job.get("query", ""),
                "apply_url":       job.get("apply_url") or link,
                "easy_apply":      job.get("easy_apply", True),
                "platform":        job.get("platform", ""),
            })
        except Exception as e:
            print(f"[Pipeline] Save failed: {e}")
            continue

        # 2. Notify frontend
        try:
            from app.services.notification_service import create_notification, NotifType
            create_notification(
                type=NotifType.JOB_MATCHED,
                body=f"{job['title']} at {job['company']} matched with {score}% score",
                metadata={
                    "job_link": link,
                    "company":  job["company"],
                    "score":    score,
                    "title":    job["title"],
                },
            )
            print(f"[Notification] New job matched — {job['title']} at {job['company']} — {score}% match")
        except Exception as e:
            print(f"[Pipeline] Notification failed: {e}")

        # 3. A2A → Outreach Agent
        try:
            _send_to_outreach_agent(job)
        except Exception as e:
            print(f"[Pipeline] Outreach dispatch error: {e}")

        # 4. Skip detection + auto-apply queue
        try:
            from app.apply.skip_detector import should_skip
            from app.apply.queue import enqueue_job
            from app.apply.ats_detector import detect_ats

            try:
                skip, reason, scores, _req_exp = should_skip(job)
            except Exception as skip_err:
                # Fail-open: if skip_detector crashes (e.g. encoding, LLM error)
                # enqueue the job anyway so it isn't silently lost
                skip   = False
                reason = ""
                scores = {}
                print(f"[Pipeline] skip_detector failed ({skip_err}) — fail-open, enqueuing")

            apply_url = job.get("apply_url") or link
            ats = detect_ats(apply_url)

            # LinkedIn-specific routing: only queue as 'linkedin' if the scraper
            # confirmed Easy Apply. External-apply LinkedIn jobs get 'linkedin_external'
            # so they skip the one-session Easy Apply worker.
            if ats == "linkedin" and not job.get("easy_apply", False):
                ats = "linkedin_external"

            if skip:
                log_job_event("pipeline", "auto_apply_skipped", job, reason=reason, ats=ats)
                print(f"[Pipeline] Skip: {job.get('title')[:50]} — {reason}")
            else:
                enqueue_job(link, ats)
                stats["queued"] += 1
                log_job_event("pipeline", "queued", job, ats=ats, skip_score=scores.get("overall"))
                print(
                    f"[Pipeline] Queued: {job['title'][:50]} @ {job['company'][:20]} "
                    f"[ats={ats}] score={scores.get('overall', '?')}"
                )
        except Exception as e:
            print(f"[Pipeline] Enqueue failed for {job.get('title')}: {e}")

    # ── Flush cache entries to DB in background ───────────────────────────────
    flush_to_db_background()

    # ── Final summary ─────────────────────────────────────────────────────────
    print(
        f"\n[Pipeline] Done — "
        f"found={stats['found']} | "
        f"already_in_db={stats['already_in_db']} | "
        f"cache_skip={stats['cache_skip']} | "
        f"cheap_filtered={stats['cheap_filtered']} | "
        f"below_threshold={stats['below_threshold']} | "
        f"matched={stats['matched']} | "
        f"queued={stats['queued']}"
    )
