# LLM-based ATS question answering — fallback for unclassified form questions.
#
# All ATS handlers call answer_question_llm() when their keyword-regex
# classification returns empty. The LLM receives the full candidate profile
# + job context and returns the most appropriate answer for the field type.
#
# Usage:
#   from app.apply.question_answerer import answer_question_llm
#   answer = await answer_question_llm(label, "text", None, job, profile)
#   answer = await answer_question_llm(label, "select", options_list, job, profile)

import asyncio
from typing import Optional

from app.rag.model import get_llm


async def answer_question_llm(
    question: str,
    field_type: str = "text",               # "text" | "radio" | "select" | "textarea"
    options: Optional[list[str]] = None,    # available choices for select / radio
    job: Optional[dict] = None,
    profile=None,
) -> str:
    """
    Ask the LLM to answer an ATS form question for the candidate.
    Wraps the blocking LLM call in a thread to avoid stalling Playwright's event loop.
    Returns empty string on any failure — callers must handle gracefully.
    """
    return await asyncio.to_thread(
        _answer_sync,
        question,
        field_type,
        options or [],
        job or {},
        profile,
    )


# ── Synchronous LLM call (runs in thread) ────────────────────────────────────

def _answer_sync(
    question: str,
    field_type: str,
    options: list[str],
    job: dict,
    profile,
) -> str:
    try:
        llm          = get_llm()
        profile_ctx  = _profile_context(profile)
        job_ctx      = _job_context(job)
        options_block = "\n".join(f"  - {o}" for o in options) if options else ""

        if field_type in ("select", "radio") and options:
            prompt = (
                f"You are filling an ATS job application for a candidate.\n\n"
                f"Candidate:\n{profile_ctx}\n\n"
                f"Job:\n{job_ctx}\n\n"
                f"Question: {question}\n\n"
                f"Available options:\n{options_block}\n\n"
                f"Pick the BEST option for this candidate. "
                f"Reply with ONLY the exact option text — no explanation."
            )
        elif field_type == "textarea":
            prompt = (
                f"You are filling an ATS job application for a candidate.\n\n"
                f"Candidate:\n{profile_ctx}\n\n"
                f"Job:\n{job_ctx}\n\n"
                f"Question: {question}\n\n"
                f"Write a concise, professional answer (2-4 sentences). "
                f"Reply with ONLY the answer text."
            )
        else:
            prompt = (
                f"You are filling an ATS job application for a candidate.\n\n"
                f"Candidate:\n{profile_ctx}\n\n"
                f"Job:\n{job_ctx}\n\n"
                f"Question: {question}\n\n"
                f"Give a short direct answer (a word, number, or brief phrase). "
                f"Reply with ONLY the answer."
            )

        raw = llm.invoke(prompt).content.strip()

        # For select / radio: verify the answer matches one of the options
        if field_type in ("select", "radio") and options:
            raw_lower = raw.lower()
            for opt in options:                        # exact match
                if opt.strip().lower() == raw_lower:
                    return opt.strip()
            for opt in options:                        # substring match
                if raw_lower in opt.lower() or opt.lower() in raw_lower:
                    return opt.strip()
            for opt in options:                        # first non-placeholder
                stripped = opt.strip()
                if stripped and stripped.lower() not in (
                    "", "select...", "-- select --", "please select", "none"
                ):
                    return stripped

        return raw

    except Exception as e:
        print(f"[QuestionAnswerer] LLM error: {e}")
        return ""


# ── Context builders ──────────────────────────────────────────────────────────

def _profile_context(profile) -> str:
    if profile is None:
        return "No profile available."
    try:
        lines: list[str] = []
        name = getattr(profile, "full_name", "") or getattr(profile, "name", "")
        if name:             lines.append(f"Name: {name}")
        if getattr(profile, "email", ""):
            lines.append(f"Email: {profile.email}")
        if getattr(profile, "city", ""):
            lines.append(f"Location: {profile.city}")

        exp = getattr(profile, "total_experience_years", 0) or getattr(profile, "total_years_exp", 0)
        if exp:              lines.append(f"Experience: {exp} years")

        role = getattr(profile, "current_role", "") or getattr(profile, "current_title", "")
        if role:             lines.append(f"Current Role: {role}")

        company = getattr(profile, "current_company", "") or getattr(profile, "current_employer", "")
        if company:          lines.append(f"Current Company: {company}")

        if getattr(profile, "expected_ctc_lpa", 0):
            lines.append(f"Expected CTC: {profile.expected_ctc_lpa} LPA")

        notice = getattr(profile, "notice_period_days", None)
        if notice is not None:
            lines.append(f"Notice Period: {'Immediate' if notice == 0 else f'{notice} days'}")

        skills = getattr(profile, "skills", [])
        if skills:           lines.append(f"Skills: {', '.join(skills[:12])}")

        if getattr(profile, "linkedin_url", ""):
            lines.append(f"LinkedIn: {profile.linkedin_url}")
        if getattr(profile, "github_url", ""):
            lines.append(f"GitHub: {profile.github_url}")
        if getattr(profile, "portfolio_url", ""):
            lines.append(f"Portfolio: {profile.portfolio_url}")

        sponsorship = getattr(profile, "needs_visa_sponsorship", None)
        if sponsorship is not None:
            lines.append(f"Needs Visa Sponsorship: {sponsorship}")

        relocate = getattr(profile, "willing_to_relocate", None)
        if relocate is not None:
            lines.append(f"Willing to Relocate: {relocate}")

        work_mode = getattr(profile, "work_mode_preference", "")
        if work_mode:        lines.append(f"Work Mode Preference: {work_mode}")

        auth = getattr(profile, "work_authorized_countries", [])
        if auth:             lines.append(f"Work Authorized In: {', '.join(auth)}")

        return "\n".join(lines) or "Profile fields are empty."
    except Exception:
        return str(profile)


def _job_context(job: dict) -> str:
    if not job:
        return "No job context."
    parts = []
    if job.get("title"):       parts.append(f"Title: {job['title']}")
    if job.get("company"):     parts.append(f"Company: {job['company']}")
    if job.get("description"): parts.append(f"Description (excerpt): {job['description'][:400]}")
    return "\n".join(parts) or "No job context."
