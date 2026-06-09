import json
import os
import glob

from app.rag.model import get_llm

_RESUME_DIR    = "temp"
_RESUME_EXTS   = (".pdf", ".docx", ".doc", ".txt", ".md")
_resume_cache: dict = {"path": None, "mtime": None, "text": ""}


def _load_full_resume() -> str:
    """
    Read the entire text of the most recently uploaded resume file.
    Result is cached and only re-read when the file changes on disk.
    """
    candidates: list[str] = []
    if os.path.isdir(_RESUME_DIR):
        for ext in _RESUME_EXTS:
            candidates.extend(glob.glob(os.path.join(_RESUME_DIR, f"*{ext}")))

    if not candidates:
        print("[Matcher] No resume file found in temp/")
        return ""

    resume_path = max(candidates, key=os.path.getmtime)
    mtime = os.path.getmtime(resume_path)

    if _resume_cache["path"] == resume_path and _resume_cache["mtime"] == mtime:
        return _resume_cache["text"]

    from app.utils.parser import load_resume
    docs = load_resume(resume_path)
    text = "\n".join(doc.page_content for doc in docs)

    _resume_cache["path"]  = resume_path
    _resume_cache["mtime"] = mtime
    _resume_cache["text"]  = text

    print(f"[Matcher] Loaded full resume from {resume_path} ({len(text)} chars)")
    return text


def match_job(job: "dict | str") -> "dict | None":
    # Accept either the full job dict or a raw description string (backward compat)
    if isinstance(job, str):
        title       = ""
        description = job
    else:
        title       = job.get("title", "")
        description = job.get("description", "")

    resume_text = _load_full_resume()
    if not resume_text:
        print("[Matcher] Skipping match — no resume loaded")
        return None

    llm = get_llm()

    prompt = f"""You are a senior technical recruiter with 15 years of experience. Your job is to assess whether this candidate is worth interviewing for this role. Think like a human — a great recruiter does not just keyword-match, they understand context, projects, transferable skills, and the difference between hard requirements and nice-to-haves. Missing a "good to have" skill should never disqualify a strong candidate.

════════════════════════════════════════════════════════════
JOB TITLE: {title}

JOB DESCRIPTION:
{description}

════════════════════════════════════════════════════════════
CANDIDATE RESUME:
{resume_text}

════════════════════════════════════════════════════════════

CANDIDATE PROFILE (read before scoring):

  Full-time experience  : ~2 years
  Target role types     : Full Stack Developer, Backend Developer, GenAI / AI Engineer
  Skills NOT present    : Node.js, Express.js, NestJS (do NOT count as matching)
  Suitable experience   : Jobs requiring 0 – 3 years of experience ONLY

  HARD RULE — JOB SUITABILITY GATE:
  If the job REQUIRES more than 3 years of experience (explicitly stated or
  implied by title: Senior / Lead / Staff / Principal / Architect / Manager),
  the candidate is NOT suitable.
  → Set score = 5 and write "Role requires >3 years — not suitable for candidate."
  This rule CANNOT be overridden by any skill match, project, or certification.

  HARD RULE — NODE.JS:
  If Node.js / Express.js / NestJS is listed as a REQUIRED (not optional) skill
  and there is no Python / Java / Go / other backend alternative in the JD,
  treat Node.js as a hard missing requirement and deduct accordingly.
  The candidate does not have Node.js; it is NOT equivalent to any of their skills.

════════════════════════════════════════════════════════════

CRITICAL HIRING POLICY

The primary objective is to identify candidates who satisfy
the required years of experience.

Experience is significantly more important than skill matching.

A candidate who is more than 3 months below the required
experience should be treated as a failed match regardless
of how well their skills align.

Skills, projects, certifications, education, internships,
open-source contributions, and transferable experience
cannot compensate for missing required experience.

Example:

Required Experience = 3 years

Candidate A:
3 years experience
70% skill match

Candidate B:
2 years experience
100% skill match

Candidate A MUST receive the higher score.

When experience fails, the final score must remain very low.
ASSESSMENT INSTRUCTIONS — follow every step carefully:

━━━ STEP 1: READ THE JD INTELLIGENTLY ━━━━━━━━━━━━━━━━━━━━
Separate what the JD is actually asking for into two buckets:

  HARD REQUIREMENTS — skills/experience the job cannot function without.
    Signals: "must have", "required", "you will", "responsible for", "X years of X", listed under "Requirements" or "Qualifications".

  OPTIONAL / NICE-TO-HAVE — things that would be a bonus but are not blocking.
    Signals: "good to have", "preferred", "plus", "bonus", "familiarity with", "exposure to", listed under "Nice to have" or "Preferred".

  CRITICAL RULE: A missing OPTIONAL skill must NEVER disqualify the candidate.
  Example: If Node.js is listed as "good to have" and the candidate doesn't have it,
           that should have zero negative impact on the score.
           If Node.js is listed as a hard requirement and the candidate has no backend
           experience at all, that IS a deduction.

━━━ STEP 2: EXPERIENCE CHECK (HIGHEST PRIORITY) ━━━━━━━━━━━━━━━━━━━━━

Experience is the MOST IMPORTANT hiring criterion.

2a. Extract required experience from the JD.

- Look for explicit requirements:
  "3+ years", "minimum 5 years", "2-4 years experience", etc.

- If experience is not explicitly stated, infer from title:

  intern/fresher/trainee = 0
  junior = 1
  associate = 2
  mid-level / mid = 2
  senior = 5   ← EXCEEDS 3-year cap → suitability gate triggers → score = 5
  lead/staff = 7   ← EXCEEDS 3-year cap → score = 5
  principal/architect = 9   ← EXCEEDS 3-year cap → score = 5

  NOTE: Any inferred requirement > 3 years triggers the suitability gate above.
        Score MUST be set to 5 regardless of skill match.

2b. Calculate candidate experience.

- Sum ALL professional experience:
  full-time, contract, freelance, consulting, internships.

- For any role with "Present" as the end date,
  use today's date.

- Calculate total experience in months first,
  then convert to years.

Example:
14 months = 1.17 years
26 months = 2.17 years

2c. STRICT EXPERIENCE GATE

gap = required_years - candidate_years

Rules:

1. gap <= 0
   → EXPERIENCE PASS

2. 0 < gap <= 0.25 years (3 months)
   → BORDERLINE PASS

3. gap > 0.25 years (more than 3 months short)
   → EXPERIENCE FAIL

CRITICAL RULE:

If experience FAILS:

- Candidate is automatically considered a poor fit.
- Skills, projects, certifications, education,
  transferable skills, open-source work,
  internships, and nice-to-have skills
  CANNOT compensate.

- Continue evaluating skills only for reporting.

- Final score MUST remain very low.

This rule overrides all other scoring rules.

━━━ STEP 3: HARD REQUIREMENT SKILL MATCH ━━━━━━━━━━━━━━━━━
For each HARD REQUIREMENT skill, determine the candidate's coverage:

  FULL MATCH — Candidate has used this exact skill professionally OR in projects.
    Also counts as full match if they have a directly equivalent skill:
    • Any Python web framework (FastAPI / Flask / Django) ↔ any other
    • Any JS framework (React / Angular / Vue / Next.js) ↔ any other
    • Any relational DB (PostgreSQL / MySQL / MSSQL) ↔ any other
    • Any cloud provider (AWS / GCP / Azure) ↔ any other
    • Any LLM orchestration framework (LangChain / LlamaIndex / LangGraph / Haystack) ↔ any other
    • Any message queue (Kafka / RabbitMQ / SQS) ↔ any other
    • Any containerization (Docker / Podman) ↔ any other
    • Any CI/CD tool (GitHub Actions / Jenkins / GitLab CI) ↔ any other

  PARTIAL MATCH — Candidate has the parent skill but not the specific tool.
    Example: JD needs "Kafka" but candidate has "RabbitMQ" — partial.
    Example: JD needs "PyTorch" but candidate has "TensorFlow" — partial.

  NO MATCH — Candidate has no evidence of this skill or any adjacent skill.

━━━ STEP 4: PROJECT & CONTEXT INTELLIGENCE ━━━━━━━━━━━━━━━
Look at the candidate's PROJECTS section carefully:
  - Does any project demonstrate the same KIND of problem the job involves?
    (e.g. built a RAG pipeline → strong signal for any GenAI/LLM role)
  - Did they use the same tech stack as this role, even if in a side project?
  - Does the scale/complexity of their projects suggest they can handle this role?

A candidate who built something real with a skill in a project should be treated
almost the same as someone who used it professionally. Weight projects heavily.

━━━ STEP 5: SCORING ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

FIRST CHECK EXPERIENCE STATUS.

═══════════════════════════════════════════════
CASE 1 — EXPERIENCE FAILED
═══════════════════════════════════════════════

Condition:

gap > 0.25 years

Scoring:

0.25 - 0.50 years short:
    score = 20

0.50 - 1.00 years short:
    score = 15

1.00 - 2.00 years short:
    score = 10

More than 2.00 years short:
    score = 5

IMPORTANT:

- Do NOT add project bonuses.
- Do NOT add skill bonuses.
- Do NOT increase score because of strong skill match.
- Do NOT increase score because of certifications.
- Do NOT increase score because of education.

The score must stay in the range above.

═══════════════════════════════════════════════
CASE 2 — EXPERIENCE PASSED
═══════════════════════════════════════════════

Condition:

gap <= 0.25 years

Start at 100.

For each HARD REQUIREMENT:

FULL MATCH:
    no deduction

PARTIAL MATCH:
    -4

NO MATCH:
    -10

Project Bonus:

+5 for strong project evidence
Maximum +15

Relevant Extra Skills:

+3 each
Maximum +10

Clamp final score:

Minimum = 55
Maximum = 100

If candidate is within 3 months of requirement
(BORDERLINE PASS):

Maximum score allowed = 60

━━━ STEP 6: HUMAN JUDGMENT CHECK ━━━━━━━━━━━━━━━━━━━━━━━━
Before finalizing, ask yourself as an experienced recruiter:
  "Would I put this candidate forward for an interview?"
  "Am I being too strict on something that can be learned in 2 weeks on the job?"
  "Is there a project or experience I am undervaluing?"
If yes to any of these, add up to 5 points and explain it in the summary.

If experience failed, the first sentence of the summary must explicitly state:

"Candidate rejected due to insufficient experience."

════════════════════════════════════════════════════════════
OUTPUT — return ONLY valid JSON, no markdown, no extra text:
{{
  "score": <integer 0-100>,
  "required_years": <float>,
  "candidate_years": <float>,
  "experience_gap": <float>,
  "hard_requirements_matched": [<skills the candidate clearly has>],
  "hard_requirements_missing": [<skills the candidate genuinely lacks>],
  "optional_skills_present": [<nice-to-have skills the candidate also has — bonus>],
  "project_highlights": [<specific projects/experience from resume relevant to this role>],
  "missing_skills": [<only hard-requirement skills with no match>],
  "matching_skills": [<all matched skills including project-based and equivalent>],
  "summary": "<3 sentences: overall fit assessment, key strengths, any concerns — written like a recruiter's shortlist note>"
}}"""

    res = llm.invoke(prompt)

    try:
        text = res.content.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
            text = text.rsplit("```", 1)[0]
        return json.loads(text.strip())
    except Exception as e:
        print(f"[Matcher] Failed to parse LLM response: {e}")
        print(f"[Matcher] Raw response: {res.content[:300]}")
        return None
