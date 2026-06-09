# CLAUDE.md — Project context for Claude Code

> Auto-loaded every session. Read this first.

## ⚡ If the user asks to "set up" / "install" / "get this running" on this machine

**Follow [`SETUP.md`](SETUP.md) phase by phase, in order.** It is the authoritative,
end-to-end runbook. Execute the shell commands yourself, run the ✅ check commands to
verify each phase, and only pause to ask the user for the **Phase 2 secrets**
(the `.env` values + 3 Google JSON files + resume) — those cannot be regenerated or
guessed and are not in this public repo.

Quick path: clone → provide secrets (Phase 2) → `pip install -r requirements.txt`
+ `playwright install chromium` → `docker-compose up -d postgres` → `npm install`
→ `start_all.bat` → open http://localhost:5173 → click **Find Jobs**.

## What this is

Multi-agent job-application assistant. React UI (`Web/`, :5173) + FastAPI
orchestrator (`rag-resume-agent/app/main.py`, :8000) + 3 A2A agents (:5002-5004)
+ 3 MCP servers (:6002-6004) + PostgreSQL (Docker, host :5433) + Google Vertex AI LLM.

19 scrapers → pipeline scores each job vs the resume with the LLM → matches saved,
queued for auto-apply, and sent to LinkedIn outreach.

## Architecture map

| Area | Path |
|------|------|
| Scrapers | `rag-resume-agent/app/scrapers/` (registry.py lists all 19) |
| Job pipeline + filters | `rag-resume-agent/app/services/job_pipeline.py` |
| LLM matcher | `rag-resume-agent/app/rag/job_matcher.py` |
| Auto-apply handlers | `rag-resume-agent/app/apply/` |
| API routes | `rag-resume-agent/app/main.py` |
| Encrypted creds store | `rag-resume-agent/app/apply/account_store.py` (Fernet) |
| Frontend components | `Web/src/components/` |

## Key facts & gotchas (verify before acting — code may have moved)

- **Candidate profile is hardcoded** in `job_pipeline.py` (cheap_filter) and
  `job_matcher.py` (LLM prompt): ~2 yrs full-time, target roles = Full Stack /
  Backend / GenAI, **no Node.js**, only jobs requiring ≤3 years. Three pre-LLM
  guards reject senior/out-of-scope/Node.js-only jobs before spending an LLM call.
- **Resume**: matcher reads the *newest* file in `rag-resume-agent/temp/`. Apply
  handlers use `RESUME_PATH` in `.env`. Both must point to a real resume.
- **LinkedIn scraping** uses a *dummy* account (`linkedin_scraper`), set via the UI
  (Settings → Account Manager), NOT the user's main account. First run waits up to
  3 min for the user's 2FA approval, then scrapes jobs + hiring posts.
- **Hiring posts** are stored as jobs with `platform="linkedin_post"` and shown in
  the dashboard's HiringPostsPanel (separate from the job table).
- **Wellfound** is blocked by DataDome (IP-bound); needs a residential proxy to work.
  Its jobs appear via Adzuna anyway. Don't waste time "fixing" it without a proxy.
- **Adzuna / Freshersworld** need a single city — they treat the comma-joined
  `JOB_LOCATION` as India-wide. Adzuna keys live in the UI (Account Manager).
- **Scrapers need real Google Chrome** (`channel="chrome"`) + `playwright install chromium`.
- **DB**: `.env.example` uses postgres/postgres @ host port 5433 to match
  `docker-compose.yml`. Tables auto-create via `app/db.py` on startup.

## Conventions

- Windows + PowerShell environment. `start_all.bat` boots all services and is
  path-independent (`%~dp0`) — never hardcode user paths back into it.
- Secrets (`.env`, `*.json`, resume, `*.pdf`) are gitignored. Public repo — never
  commit them. `.env.example` (placeholders) is the safe committed template.
- Don't commit `data/` (FAISS index, browser profiles, logs) or `venv/`.
