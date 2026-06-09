# skip_detector.py
#
# Dynamic, resume-aware job filtering engine.
# Architecture:
#   Resume (RAG) → CandidateProfile → JD Analyzer → Match Engine → skip/apply/notify
#
# Design principles:
#   - Candidate data drives all experience/skills filtering (nothing hardcoded)
#   - Sponsorship/clearance are static legal filters — do not depend on candidate
#   - Returns a scoring breakdown, not just a boolean, for future tuning
#   - Module-level profile cache so LLM is called once per process, not per job
#   - Multi-tenant ready: pass CandidateProfile explicitly to bypass global cache

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from app.apply.candidate_profile import (
    CandidateProfile,
    get_candidate_profile,
    invalidate_profile_cache,
)


# ── Sponsorship & Clearance Patterns ─────────────────────────────────────────
# Static legal filters. A match is an unconditional skip regardless of candidate.

_SPONSORSHIP_PATTERNS = [
    r"(no|not|cannot|won't|will\s+not)\s+(provide|offer|sponsor)\s+(visa|work\s*auth|sponsorship)",
    r"(visa\s+sponsorship|work\s+authorization)\s+(is\s+)?(not\s+available|not\s+provided|unavailable)",
    r"us\s+citizens?\s+only",
    r"must\s+be\s+(a\s+)?(us|united\s+states)\s+(citizen|national|resident|person)",
    r"authorized\s+to\s+work\s+in\s+the\s+u\.?s\.?\s+without\s+sponsorship",
    r"no\s+h\-?1b",
    r"active\s+(secret|top\s+secret|ts\s*/\s*sci)\s+clearance",
    r"security\s+clearance\s+required",
]
_SPONSORSHIP_RE = [re.compile(p, re.IGNORECASE) for p in _SPONSORSHIP_PATTERNS]


# ── Experience Extraction Patterns ────────────────────────────────────────────
# Ordered specific → general to avoid false-positive matches.

_EXPERIENCE_PATTERNS = [
    r"(\d+)\+?\s+years?\s+of\s+(?:relevant\s+|professional\s+|industry\s+)?experience",
    r"minimum\s+of?\s+(\d+)\s+years?",
    r"at\s+least\s+(\d+)\s+years?",
    r"(\d+)\s+to\s+\d+\s+years?\s+(?:of\s+)?experience",   # "3 to 5 years"
    r"(\d+)\+\s+years?",
    r"(\d+)\s+years?\s+experience",
]
_EXPERIENCE_RE = [re.compile(p, re.IGNORECASE) for p in _EXPERIENCE_PATTERNS]

# Seniority keyword → implied minimum years when no explicit number is found.
# Sorted descending so "principal staff" matches "principal" (9yr) before "staff" (7yr).
_SENIORITY_YEARS: dict[str, float] = {
    "intern":     0.0,
    "entry":      0.0,
    "junior":     1.0,
    "associate":  2.0,
    "mid":        3.0,
    "senior":     5.0,
    "lead":       6.0,
    "staff":      7.0,
    "architect":  8.0,
    "principal":  9.0,
    "director":  10.0,
    "vp":        12.0,
}


# ── Candidate Profile ─────────────────────────────────────────────────────────



# get_candidate_profile and invalidate_profile_cache are imported from candidate_profile above.


# ── Helper: Sponsorship Detection ─────────────────────────────────────────────

def detect_sponsorship_restrictions(text: str) -> Optional[str]:
    """
    Returns the matched restriction snippet if the JD has a visa/clearance
    restriction, else None. This is a hard filter — no candidate can override it.
    """
    for pat in _SPONSORSHIP_RE:
        m = pat.search(text)
        if m:
            return m.group(0)
    return None


# ── Helper: Experience Extraction ─────────────────────────────────────────────

def extract_required_experience(jd_text: str) -> Optional[float]:
    """
    Extracts the minimum required years of experience from a job description.

    Strategy:
      1. Regex patterns for explicit numbers (e.g. "5+ years of experience")
      2. Seniority keyword heuristics (e.g. "senior" → 5yr, "principal" → 9yr)
      3. Returns None if undetermined — caller should not penalize

    Future extension: swap step 2 for an LLM call if regex miss rate is high.
    """
    # 1. Explicit number patterns
    for pat in _EXPERIENCE_RE:
        m = pat.search(jd_text)
        if m:
            try:
                return float(m.group(1))
            except (IndexError, ValueError):
                continue

    # 2. Seniority keyword heuristics (highest value wins)
    lower = jd_text.lower()
    matched_years = [
        years
        for keyword, years in sorted(_SENIORITY_YEARS.items(),
                                     key=lambda kv: kv[1], reverse=True)
        if re.search(rf"\b{keyword}\b", lower)
    ]
    return matched_years[0] if matched_years else None


# ── Helper: Match Scoring ─────────────────────────────────────────────────────

def calculate_match_score(
    candidate: CandidateProfile,
    job: dict,
    required_exp: Optional[float],
) -> dict:
    """
    Returns a score breakdown (all 0-100):
    {
        "experience_score": int,
        "skills_score":     int,
        "location_score":   int,
        "visa_score":       int,   # 0 = hard mismatch
        "overall":          int    # weighted average
    }

    Weights: experience 35%, skills 35%, location 20%, visa 10%.
    A visa_score of 0 tanks the overall even with perfect other scores.
    """
    jd_text = (job.get("description", "") + " " + job.get("title", "")).lower()

    # ── Experience ────────────────────────────────────────────────────────────
    if required_exp is None:
        exp_score = 80                                          # unknown = assume OK
    else:
        gap = required_exp - candidate.total_experience_years
        if gap <= 0:
            exp_score = 100                                     # meets or exceeds
        elif gap <= candidate.experience_tolerance:
            exp_score = 70                                      # within tolerance
        elif gap <= 2:
            exp_score = 40                                      # stretch role
        else:
            exp_score = 0                                       # unreachable

    # ── Skills ────────────────────────────────────────────────────────────────
    if not candidate.skills:
        skills_score = 60                                       # no resume = neutral
    else:
        matched      = sum(1 for sk in candidate.skills if sk in jd_text)
        # ×200 factor: even 50% skill overlap → 100. Broad JDs shouldn't penalise.
        skills_score = min(100, int((matched / len(candidate.skills)) * 200))

    # ── Location ──────────────────────────────────────────────────────────────
    if not candidate.preferred_locations:
        location_score = 80                                     # unknown = flexible
    else:
        jd_lower       = job.get("description", "").lower()
        location_hit   = any(loc in jd_lower for loc in candidate.preferred_locations)
        remote_ok      = "remote" in jd_lower
        location_score = 100 if (location_hit or remote_ok) else 40

    # ── Visa compatibility ────────────────────────────────────────────────────
    restriction = detect_sponsorship_restrictions(job.get("description", ""))
    # Hard mismatch: candidate needs sponsorship but this job won't provide it
    needs_visa  = getattr(candidate, "needs_visa_sponsorship", False) or getattr(candidate, "visa_required", False)
    visa_score  = 0 if (needs_visa and restriction) else 100

    # ── Weighted overall ──────────────────────────────────────────────────────
    overall = int(
        exp_score      * 0.35 +
        skills_score   * 0.35 +
        location_score * 0.20 +
        visa_score     * 0.10
    )

    return {
        "experience_score": exp_score,
        "skills_score":     skills_score,
        "location_score":   location_score,
        "visa_score":       visa_score,
        "overall":          overall,
    }


# ── Main Entry Point ──────────────────────────────────────────────────────────

def should_skip(
    job: dict,
    candidate: Optional[CandidateProfile] = None,
    min_overall_score: int = 40,
) -> tuple[bool, str, dict, Optional[float]]:
    """
    Primary API for the pipeline.

    Returns: (should_skip, skip_reason, match_scores, required_exp_years)

    Checks in fail-fast order (cheapest first):
      1. Notify-only platform flag  (scrapers set easy_apply=False for Toptal/Upwork)
      2. Description too short      (scraper error — no real JD to parse)
      3. Sponsorship restriction    (hard legal/visa filter — no scoring needed)
      4. Experience gap > tolerance+2yr  (dynamic, from resume)
      5. Overall match score below threshold
    """
    description = job.get("description", "")
    easy_apply  = job.get("easy_apply", True)

    # 1. Platform-level flag
    if easy_apply is False:
        return True, "notify_only platform — no auto-apply", {}, None

    # 2. Scraper sanity check
    if len(description.strip()) < 100:
        return True, "description too short (likely scraper error)", {}, None

    # 3. Sponsorship — hard filter, no candidate context needed
    restriction = detect_sponsorship_restrictions(description)
    if restriction:
        return True, f"sponsorship restriction: '{restriction[:80]}'", {}, None

    # 4-5. Dynamic experience + full scoring
    if candidate is None:
        candidate = get_candidate_profile()

    required_exp = extract_required_experience(description)
    scores       = calculate_match_score(candidate, job, required_exp)

    # Experience hard gate: gap exceeds tolerance by more than 2 years
    if required_exp is not None:
        gap = required_exp - candidate.total_experience_years
        if gap > candidate.experience_tolerance + 2:
            reason = (
                f"experience gap: requires {required_exp}yr, "
                f"candidate has {candidate.total_experience_years}yr "
                f"(tolerance: {candidate.experience_tolerance}yr)"
            )
            return True, reason, scores, required_exp

    # Overall score gate
    if scores["overall"] < min_overall_score:
        reason = (
            f"low match score: {scores['overall']}/100 "
            f"(exp={scores['experience_score']}, "
            f"skills={scores['skills_score']}, "
            f"loc={scores['location_score']}, "
            f"visa={scores['visa_score']})"
        )
        return True, reason, scores, required_exp

    return False, "", scores, required_exp
