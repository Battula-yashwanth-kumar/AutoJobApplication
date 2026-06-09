# 🚀 Setup Guide — RAG Job Agent

This is a **complete, autonomous runbook** for setting up the app end-to-end on a
fresh laptop. It is written so that **either you or Claude** can follow it
step-by-step. Claude: execute each phase in order, verify with the check commands,
and stop to ask the user only for the items in **Phase 2 (secrets)**.

---

## 📦 What this project is

A multi-agent job-application assistant:

| Layer | Tech | Ports |
|-------|------|-------|
| Frontend | React + Vite (`Web/`) | 5173 |
| API / Orchestrator | FastAPI (`rag-resume-agent/app/main.py`) | 8000 |
| A2A Agents | job / resume / outreach | 5002 / 5003 / 5004 |
| MCP Servers | job / resume / outreach | 6002 / 6003 / 6004 |
| Database | PostgreSQL (Docker) | 5433 → 5432 |
| LLM | Google Vertex AI (Gemini) | — |

19 job scrapers feed a pipeline that scores each job against the resume with the
LLM, then queues matches for auto-apply and LinkedIn outreach.

---

## ✅ Prerequisites (install first)

| Tool | Version | Notes |
|------|---------|-------|
| **Python** | 3.11 | `python --version` |
| **Node.js** | 18+ | `node --version` |
| **Google Chrome** | latest | Required — scrapers launch real Chrome (`channel="chrome"`) |
| **Docker Desktop** | latest | Runs PostgreSQL; must be **running** before Phase 4 |
| **Git** | any | Already used to clone this |

---

## Phase 1 — Clone

```bash
git clone https://github.com/Battula-yashwanth-kumar/AutoJobApplication.git
cd AutoJobApplication
```

---

## Phase 2 — Provide secrets (USER ACTION REQUIRED) 🔑

These are **gitignored** (never in the public repo). You must hand-carry them from
your other laptop (USB / Google Drive / secure email) into the exact locations below.

| File | Destination | What it is |
|------|-------------|-----------|
| `.env` *(or fill `.env.example`)* | `rag-resume-agent/.env` | All API keys + config |
| `credentials.json` | `rag-resume-agent/credentials.json` | Gmail OAuth client |
| `service-account.json` | `rag-resume-agent/service-account.json` | Vertex AI service account |
| `token.json` | `rag-resume-agent/token.json` | Gmail token (optional; re-auth if expired) |
| Your resume (`.pdf`/`.docx`) | `rag-resume-agent/temp/` | Matcher reads newest file here |

**If you don't have a `.env`**, create one from the template and fill the `<...>` values:
```bash
cd rag-resume-agent
copy .env.example .env        # Windows
# cp .env.example .env        # macOS/Linux
```
Then generate a fresh encryption key and paste it into `.env` as `ATS_FERNET_KEY`:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

> Secrets that have **no default** and must be supplied: `APIFY_API_TOKEN`,
> `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `TWOCAPTCHA_API_KEY`, `ATS_FERNET_KEY`,
> plus the 3 Google JSON files. Without `service-account.json` the LLM cannot
> score jobs (everything matches 0).

---

## Phase 3 — Backend (Python)

```bash
cd rag-resume-agent

python -m venv venv
venv\Scripts\activate            # Windows
# source venv/bin/activate       # macOS/Linux

pip install -r requirements.txt

# ❗ REQUIRED — install the browser Playwright drives for scraping
playwright install chromium
```

**Check:**
```bash
python -c "import fastapi, playwright, playwright_stealth, nodriver; print('backend deps OK')"
```

---

## Phase 4 — Database (PostgreSQL via Docker)

Make sure **Docker Desktop is running**, then:
```bash
# from rag-resume-agent/
docker-compose up -d postgres
```
This exposes Postgres on **host port 5433** with `postgres` / `postgres` / `jobs_db`.
The `.env.example` already points at these values. Tables auto-create on first
backend start (see `app/db.py`).

**Check:**
```bash
docker ps                        # postgres_db should be "Up"
```

> If you prefer a Postgres you already run elsewhere, edit the `POSTGRES_*`
> values in `.env` to match it instead.

---

## Phase 5 — Frontend (React)

```bash
cd ../Web
npm install
```

**Check:**
```bash
npm run build                    # should compile with no TS errors
```

---

## Phase 6 — Run everything

```bash
cd ../rag-resume-agent
start_all.bat
```

`start_all.bat` is **path-independent** (uses its own folder), so no editing is
needed on a new laptop. It opens separate windows for the 3 MCP servers, 3 A2A
agents, FastAPI, and the React UI.

Open **http://localhost:5173** — the dashboard.

---

## Phase 7 — Verify end-to-end

| Check | Command / Action | Expected |
|-------|------------------|----------|
| API up | `curl http://localhost:8000/api/stats` | JSON with totals |
| UI up | open http://localhost:5173 | Dashboard loads |
| DB | `curl http://localhost:8000/api/jobs` | `[]` or job list |
| Accounts | Settings → Account Manager | Add `linkedin_scraper` (dummy acct) + `adzuna` keys |
| Pipeline | click **Find Jobs** | Scrapers run; jobs + hiring posts appear |

First pipeline run: **LinkedIn will send a 2FA prompt** to the dummy account's
phone/email. Approve it within 3 minutes — the scraper waits, then continues with
full access. The session is cached for later runs.

---

## 🩺 Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Every job scores 0 | No `service-account.json` / Vertex AI auth | Place the JSON; check `GOOGLE_CLOUD_PROJECT` |
| `playwright: Executable doesn't exist` | Browser not installed | `playwright install chromium` |
| Scrapers all fail to launch | Chrome not installed | Install Google Chrome |
| DB connection refused | Docker not running / wrong port | `docker-compose up -d postgres`; confirm `.env` port = 5433 |
| Gmail sync error `invalid_grant` | `token.json` expired | Delete `token.json`, click **Sync Emails**, complete OAuth |
| Wellfound returns 0 | DataDome IP block (known) | Expected; Wellfound jobs come via Adzuna |
| Naukri fails | No `TWOCAPTCHA_API_KEY` | Add key, or accept Naukri being skipped |

---

## 🔐 Security note

This repo is **public**. Never commit `.env`, `credentials.json`,
`service-account.json`, `token.json`, or your resume — they stay local and are
already in `.gitignore`. `.env.example` (placeholders only) is the safe template.
