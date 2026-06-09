# Fetches the candidate's complete profile from the RAG knowledge base.
# The user uploads a personal document to RAG containing all personal,
# professional, and preference details. This module queries RAG + uses
# LLM to extract a structured CandidateProfile object.
#
# Single cache per process — call invalidate() after a new doc is uploaded.
# All apply handlers, skip_detector, and cover_letter use this profile.

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Optional


# ── Profile Dataclass ─────────────────────────────────────────────────────────

@dataclass
class CandidateProfile:
    """
    Complete candidate profile extracted from the RAG personal document.
    Every field the apply system needs lives here — no env vars for personal data.
    """

    # ── Identity ──────────────────────────────────────────────────────────────
    name:              str  = ""
    phone:             str  = ""
    email:             str  = ""
    city:              str  = ""
    nationality:       str  = ""
    linkedin_url:      str  = ""
    github_url:        str  = ""
    portfolio_url:     str  = ""

    # ── Career ────────────────────────────────────────────────────────────────
    total_experience_years:     float = 0.0
    current_company:            str   = ""
    current_role:               str   = ""
    current_ctc_lpa:            float = 0.0
    expected_ctc_lpa:           float = 0.0
    notice_period_days:         int   = 0       # 0 = immediate joiner
    currently_serving_notice:   bool  = False

    # ── Skills & Education ────────────────────────────────────────────────────
    skills:                 list[str] = field(default_factory=list)
    preferred_roles:        list[str] = field(default_factory=list)
    highest_education:      str       = "Bachelor's"
    languages:              list[str] = field(default_factory=lambda: ["english"])

    # ── Preferences ───────────────────────────────────────────────────────────
    work_mode_preference:   str       = "remote"    # remote | hybrid | onsite
    willing_to_relocate:    bool      = True
    preferred_locations:    list[str] = field(default_factory=list)

    # ── Authorization ─────────────────────────────────────────────────────────
    work_authorized_countries: list[str] = field(default_factory=lambda: ["india"])
    needs_visa_sponsorship:    bool      = False

    # ── Skip detector tuning ──────────────────────────────────────────────────
    experience_tolerance:   float = 1.0     # years of slack above total_experience_years


# ── RAG Extraction ────────────────────────────────────────────────────────────

_EXTRACTION_PROMPT = """
You are extracting structured profile information from a personal document.
The document is the candidate's complete self-description: career history,
skills, preferences, contact details, and expectations.

Today's date: {today}

Document:
{context}

Extract every available field and return ONLY valid JSON matching this schema
(use null for any field you cannot find — do NOT guess):

IMPORTANT for total_experience_years:
- Look at ALL work experience entries (jobs + internships) and their date ranges.
- For any role ending in "Present", use today's date ({today}) as the end date.
- Calculate duration of each role in years (as a decimal, e.g. 8 months = 0.67).
- Sum all durations including internships for the full total.
- Do NOT hardcode — always calculate from the actual dates in the document.

{{
    "name":                      "<full name>",
    "phone":                     "<phone with country code>",
    "email":                     "<email address>",
    "city":                      "<current city>",
    "nationality":               "<nationality>",
    "linkedin_url":              "<LinkedIn profile URL>",
    "github_url":                "<GitHub URL>",
    "portfolio_url":             "<portfolio/website URL>",

    "total_experience_years":    <float — calculated from all date ranges including internships>,
    "current_company":           "<company name>",
    "current_role":              "<job title>",
    "current_ctc_lpa":           <float — current salary in LPA, 0 if fresher>,
    "expected_ctc_lpa":          <float — expected salary in LPA>,
    "notice_period_days":        <int — 0 means immediate joiner>,
    "currently_serving_notice":  <true/false>,

    "skills":                    [<lowercase list of tech skills, tools, frameworks>],
    "preferred_roles":           [<lowercase job titles the candidate targets>],
    "highest_education":         "<Bachelor's | Master's | PhD | Diploma | High School>",
    "languages":                 [<lowercase spoken/written languages>],

    "work_mode_preference":      "<remote | hybrid | onsite — pick ONE that best fits>",
    "willing_to_relocate":       <true/false>,
    "preferred_locations":       [<lowercase city names>],

    "work_authorized_countries": [<lowercase country names where legally authorized>],
    "needs_visa_sponsorship":    <true/false>,

    "experience_tolerance":      1.0
}}
"""

# ── RAG query strategy ────────────────────────────────────────────────────────
# Multiple targeted queries cover the whole personal doc even if it is chunked.
_RAG_QUERIES = [
    "name phone email city location contact details",
    "total years experience current company role notice period",
    "current CTC expected salary LPA package compensation",
    "skills expertise technologies frameworks tools",
    "education degree qualification",
    "work authorization visa sponsorship countries",
    "relocation preference remote hybrid onsite work mode",
    "preferred roles job titles career goals expectations",
    "LinkedIn GitHub portfolio website",
]


def _fetch_rag_context() -> str:
    """
    Runs multiple targeted queries against the RAG knowledge base and
    concatenates the results. Multiple queries ensure full coverage even
    when the personal doc is split across several chunks.
    """
    from app.rag.retriever import hybrid_retriever

    sections: list[str] = []
    seen:     set[str]  = set()

    for query in _RAG_QUERIES:
        try:
            chunk = hybrid_retriever(query)
            if chunk and chunk not in seen:
                seen.add(chunk)
                sections.append(chunk)
        except Exception as e:
            print(f"[CandidateProfile] RAG query failed ('{query}'): {e}")

    return "\n\n---\n\n".join(sections)


def _extract_profile(context: str) -> CandidateProfile:
    """
    Calls the LLM with the concatenated RAG context and parses the JSON response
    into a CandidateProfile. Falls back to empty defaults on any failure.
    """
    from app.rag.model import get_llm

    llm    = get_llm()
    prompt = _EXTRACTION_PROMPT.format(
        context=context[:4000],
        today=date.today().strftime("%B %Y"),
    )

    try:
        resp = llm.invoke(prompt)
        text = resp.content.strip()

        # Strip markdown code fences if present
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0]

        data = json.loads(text.strip())

        def _str(k: str, d: str = "") -> str:
            v = data.get(k)
            return str(v).strip() if v else d

        def _float(k: str, d: float = 0.0) -> float:
            try:    return float(data.get(k) or d)
            except: return d

        def _int(k: str, d: int = 0) -> int:
            try:    return int(data.get(k) or d)
            except: return d

        def _bool(k: str, d: bool = False) -> bool:
            v = data.get(k)
            if v is None: return d
            if isinstance(v, bool): return v
            return str(v).lower() in ("true", "yes", "1")

        def _list(k: str) -> list[str]:
            v = data.get(k)
            if isinstance(v, list):
                return [str(i).lower().strip() for i in v if i]
            return []

        profile = CandidateProfile(
            name                     = _str("name"),
            phone                    = _str("phone"),
            email                    = _str("email"),
            city                     = _str("city"),
            nationality              = _str("nationality", "Indian"),
            linkedin_url             = _str("linkedin_url"),
            github_url               = _str("github_url"),
            portfolio_url            = _str("portfolio_url"),

            total_experience_years   = _float("total_experience_years"),
            current_company          = _str("current_company"),
            current_role             = _str("current_role"),
            current_ctc_lpa          = _float("current_ctc_lpa"),
            expected_ctc_lpa         = _float("expected_ctc_lpa"),
            notice_period_days       = _int("notice_period_days"),
            currently_serving_notice = _bool("currently_serving_notice"),

            skills                   = _list("skills"),
            preferred_roles          = _list("preferred_roles"),
            highest_education        = _str("highest_education", "Bachelor's"),
            languages                = _list("languages") or ["english"],

            work_mode_preference     = _str("work_mode_preference", "remote"),
            willing_to_relocate      = _bool("willing_to_relocate", True),
            preferred_locations      = _list("preferred_locations"),

            work_authorized_countries= _list("work_authorized_countries") or ["india"],
            needs_visa_sponsorship   = _bool("needs_visa_sponsorship"),

            experience_tolerance     = _float("experience_tolerance", 1.0),
        )

        print(
            f"[CandidateProfile] Loaded from RAG -- "
            f"{profile.name} | {profile.total_experience_years}yr exp | "
            f"{len(profile.skills)} skills | notice={profile.notice_period_days}d | "
            f"CTC={profile.current_ctc_lpa}->{profile.expected_ctc_lpa} LPA"
        )
        return profile

    except Exception as e:
        print(f"[CandidateProfile] LLM extraction failed: {e}")
        return CandidateProfile()


# ── Module-level Cache ────────────────────────────────────────────────────────

_cache: Optional[CandidateProfile] = None


def get_candidate_profile(force_refresh: bool = False) -> CandidateProfile:
    """
    Returns the cached candidate profile.
    On first call (or after invalidate_profile_cache()), fetches from RAG + LLM.
    Subsequent calls within the same process return the cached result instantly.
    """
    global _cache
    if _cache is not None and not force_refresh:
        return _cache
    print("[CandidateProfile] Fetching profile from RAG...")
    context = _fetch_rag_context()
    _cache  = _extract_profile(context)
    return _cache


def invalidate_profile_cache():
    """
    Call this from /upload endpoint after the user uploads a new personal doc.
    Forces the next apply/pipeline run to re-fetch from the updated RAG.
    """
    global _cache
    _cache = None
    print("[CandidateProfile] Cache cleared — will re-fetch on next use.")
