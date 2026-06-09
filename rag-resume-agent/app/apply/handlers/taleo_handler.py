# Handles Oracle Taleo ATS apply flow.
#
# Flow:
#   1. Launch persistent browser per tenant (data/taleo_profiles/<tenant>/)
#   2. Navigate to job URL → convert jobdetail.ftl → jobapply.ftl (or click Apply)
#   3. Login or create Taleo profile (includes security-question registration)
#   4. Multi-step wizard: My Information → My Experience → Education →
#      Screening Questions → Attachments → Review → Submit
#
# Credentials: account_store.get_email("taleo") / get_password("taleo")
# Profile:     get_candidate_profile() — RAG knowledge base

import asyncio
import os
import re
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile
from app.apply.account_store import get_email, get_password
from app.linkedin.browser import random_delay
from app.apply.question_answerer import answer_question_llm

_PROFILE_BASE = "data/taleo_profiles"

# ── Login / Account ───────────────────────────────────────────────────────────
_USERNAME_INPUT = 'input[name="ftlUserName"], input[id*="userName"], input[type="email"]'
_PASS_INPUT     = 'input[name="ftlPassword"], input[id*="password"], input[type="password"]'
_CONFIRM_PASS   = 'input[id*="confirmPassword"], input[name*="confirmPassword"], input[id*="passwordConfirm"]'
_LOGIN_BTN      = 'button:has-text("Sign In"), input[value="Sign In"], input[value="Login"], a:has-text("Sign In")'
_CREATE_LINK    = 'a:has-text("Create Profile"), a:has-text("New User"), a:has-text("Register")'
_LOGGED_IN      = '.signout-link, a:has-text("Sign Out"), a[href*="logout"]'
_ERROR_MSG      = '.OraErrorMessage, .errorMessage, div[class*="error"]'

# ── Apply button ──────────────────────────────────────────────────────────────
_APPLY_BTN = [
    '#applyButton',
    'a:has-text("Apply Now")',
    'a:has-text("Apply for this Job")',
    'input[value="Apply Now"]',
    '.OraApplyNow',
    'button:has-text("Apply")',
]

_ALREADY_APPLIED = [
    'span:has-text("Already Applied")',
    'div:has-text("You have already applied")',
    '.applied-status',
]

# ── Wizard navigation ─────────────────────────────────────────────────────────
_NEXT_BTN = [
    'a:has-text("Next")',
    'input[value="Next >"]',
    'button:has-text("Next")',
    '.OraBtn:has-text("Next")',
    'a[id*="next"]',
]
_SUBMIT_BTN = [
    'a:has-text("Submit")',
    'input[value="Submit"]',
    'button:has-text("Submit")',
    '.OraBtn:has-text("Submit")',
]

# ── Contact fields ────────────────────────────────────────────────────────────
_FIRST_NAME   = 'input[id*="firstName"], input[name*="firstName"]'
_LAST_NAME    = 'input[id*="lastName"],  input[name*="lastName"]'
_EMAIL_FLD    = 'input[id*="email"],     input[name*="email"]'
_PHONE        = 'input[id*="phone"],     input[name*="phone"]'
_CITY         = 'input[id*="city"],      input[name*="city"]'
_COUNTRY      = 'select[id*="country"],  select[name*="country"]'

# ── Resume / Cover letter ─────────────────────────────────────────────────────
_RESUME_INPUT  = 'input[type="file"]'
_RESUME_ATTACH = 'a:has-text("Attach"), a:has-text("Upload"), button:has-text("Upload")'
_COVER_LETTER  = 'textarea[id*="coverLetter"], textarea[name*="coverLetter"], textarea[placeholder*="cover"]'

# ── Success signals ───────────────────────────────────────────────────────────
_SUCCESS = [
    'span:has-text("Application Submitted")',
    'div:has-text("Thank you for applying")',
    'div:has-text("submission was successful")',
    '.OraSuccessMessage',
    'h1:has-text("Complete")',
]

# ── Question classifiers ──────────────────────────────────────────────────────
_RE_WORK_AUTH = re.compile(r"authorized|eligible|legal.*work|right to work",    re.I)
_RE_VISA      = re.compile(r"require.*sponsor|visa sponsor|need.*visa|sponsor",  re.I)
_RE_AGE       = re.compile(r"18 years|over 18|age requirement",                  re.I)
_RE_RELOCATE  = re.compile(r"relocat",                                           re.I)
_RE_EXP_YEARS = re.compile(r"years.*experience|experience.*years|how many years",re.I)
_RE_SALARY    = re.compile(r"salary|compensation|expected.*ctc|current.*ctc",    re.I)
_RE_LINKEDIN  = re.compile(r"linkedin",                                          re.I)
_RE_NOTICE    = re.compile(r"notice period|available.*start|when.*start",        re.I)


def _extract_tenant(url: str) -> str:
    m = re.search(r"(?:https?://)?([^./]+)\.taleo\.net", url, re.IGNORECASE)
    return m.group(1) if m else "default"


def _safe_dir(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", name)


def _apply_url(job_url: str) -> Optional[str]:
    """Convert jobdetail.ftl → jobapply.ftl for direct navigation."""
    if "jobdetail.ftl" in job_url:
        return job_url.replace("jobdetail.ftl", "jobapply.ftl")
    return None


class TaleoHandler(BaseHandler):
    ats_type = "taleo"

    async def apply(self, job: dict) -> bool:
        tenant      = _extract_tenant(job.get("link", ""))
        profile_dir = os.path.join(_PROFILE_BASE, _safe_dir(tenant))
        os.makedirs(profile_dir, exist_ok=True)

        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=profile_dir,
                headless=False,
                args=["--start-maximized"],
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()
            try:
                return await self._apply_flow(page, job)
            finally:
                await page.close()

    # ── Main flow ─────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()
        link    = job.get("link", "")

        await page.goto(link, wait_until="domcontentloaded")
        await random_delay(2, 3)

        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Taleo] Already applied: {job.get('title')}")
                return True

        # Direct apply URL conversion (skips detail page click)
        direct = _apply_url(link)
        if direct:
            await page.goto(direct, wait_until="domcontentloaded")
            await random_delay(2, 3)
        else:
            clicked = False
            for sel in _APPLY_BTN:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=3000):
                    await btn.click()
                    clicked = True
                    print("[Taleo] Clicked Apply")
                    break
            if not clicked:
                print(f"[Taleo] No Apply button found: {link}")
                return False
            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)

        if await self._needs_login(page):
            if not await self._ensure_logged_in(page):
                print("[Taleo] Could not log in — skipping")
                return False
            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)

        return await self._run_wizard(page, job, profile)

    # ── Login / Account ───────────────────────────────────────────────────────

    async def _needs_login(self, page: Page) -> bool:
        for sel in [_USERNAME_INPUT, _LOGIN_BTN, _CREATE_LINK]:
            if await page.locator(sel).is_visible(timeout=2000):
                return True
        return False

    async def _ensure_logged_in(self, page: Page) -> bool:
        email    = get_email("taleo")
        password = get_password("taleo")
        if not email or not password:
            print("[Taleo] No credentials in account store")
            return False

        print("[Taleo] Logging in...")
        try:
            inp = page.locator(_USERNAME_INPUT).first
            if await inp.is_visible(timeout=3000):
                await inp.fill(email)
                await random_delay(0.3, 0.6)

            pw_inp = page.locator(_PASS_INPUT).first
            if await pw_inp.is_visible(timeout=2000):
                await pw_inp.fill(password)
                await random_delay(0.3, 0.6)

            for sel in _LOGIN_BTN.split(", "):
                btn = page.locator(sel.strip()).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    break

            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)

            if await page.locator(_LOGGED_IN).is_visible(timeout=4000):
                print("[Taleo] Logged in")
                return True

            # No session cookie yet — URL may have left the login page anyway
            if "login" not in page.url.lower() and "sign" not in page.url.lower():
                print("[Taleo] Logged in (URL check)")
                return True

            if await page.locator(_ERROR_MSG).is_visible(timeout=2000):
                print("[Taleo] Login error — trying account creation")
                return await self._create_account(page, email, password)

            return False

        except Exception as e:
            print(f"[Taleo] Login error: {e}")
            return False

    async def _create_account(self, page: Page, email: str, password: str) -> bool:
        profile = get_candidate_profile()
        try:
            create_link = page.locator(_CREATE_LINK).first
            if not await create_link.is_visible(timeout=3000):
                print("[Taleo] No create profile link found")
                return False

            await create_link.click()
            await page.wait_for_load_state("networkidle")
            await random_delay(1.5, 2.5)

            parts = (profile.full_name or "").split(" ", 1)
            first, last = parts[0], (parts[1] if len(parts) > 1 else "")

            for sel, val in [
                (_FIRST_NAME,   first),
                (_LAST_NAME,    last),
                (_EMAIL_FLD,    email),
                (_PASS_INPUT,   password),
            ]:
                inp = page.locator(sel).first
                if await inp.is_visible(timeout=2000):
                    await inp.fill(val)
                    await random_delay(0.3, 0.6)

            if await page.locator(_CONFIRM_PASS).is_visible(timeout=2000):
                await page.locator(_CONFIRM_PASS).first.fill(password)
                await random_delay(0.3, 0.5)

            # Taleo sometimes requires a security question
            sq_sel = 'select[id*="secretQuestion"], select[name*="secretQuestion"]'
            if await page.locator(sq_sel).is_visible(timeout=2000):
                try:
                    await page.locator(sq_sel).first.select_option(index=1)
                except Exception:
                    pass
                sq_ans = 'input[id*="secretAnswer"], input[name*="secretAnswer"]'
                if await page.locator(sq_ans).is_visible(timeout=1000):
                    await page.locator(sq_ans).first.fill("answer")
                    await random_delay(0.3, 0.5)

            for sel in [
                'button:has-text("Create Profile")',
                'input[value="Create Profile"]',
                'button:has-text("Register")',
                'input[type="submit"]',
            ]:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    break

            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)
            print("[Taleo] Account created")
            return True

        except Exception as e:
            print(f"[Taleo] Account creation error: {e}")
            return False

    # ── Wizard ────────────────────────────────────────────────────────────────

    async def _run_wizard(self, page: Page, job: dict, profile) -> bool:
        for _step in range(12):
            await random_delay(1, 2)
            page_text = (await page.inner_text("body")).lower()

            if any(k in page_text for k in ["my information", "personal information", "contact information"]):
                await self._fill_my_information(page, profile)
            elif any(k in page_text for k in ["my experience", "work experience", "employment"]):
                await self._fill_my_experience(page, profile, job)
            elif "education" in page_text:
                await self._fill_education(page, profile)
            elif any(k in page_text for k in ["attachments", "resume", "upload document"]):
                await self._upload_resume_taleo(page, job)
            elif any(k in page_text for k in ["screening question", "additional question", "questionnaire"]):
                await self._fill_questions(page, job, profile)
            elif any(k in page_text for k in ["review", "confirm application", "summary"]):
                return await self._submit_application(page, job)

            for sel in _SUCCESS:
                if await page.locator(sel).is_visible(timeout=2000):
                    print(f"[Taleo] Applied: {job.get('title')}")
                    return True

            next_clicked = False
            for sel in _NEXT_BTN:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    next_clicked = True
                    await page.wait_for_load_state("networkidle")
                    await random_delay(1, 2)
                    break
            if not next_clicked:
                return await self._submit_application(page, job)

        print("[Taleo] Wizard exceeded max steps")
        return False

    # ── My Information ────────────────────────────────────────────────────────

    async def _fill_my_information(self, page: Page, profile) -> None:
        parts = (profile.full_name or "").split(" ", 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")

        for sel, val in [
            (_FIRST_NAME, first),
            (_LAST_NAME,  last),
            (_EMAIL_FLD,  getattr(profile, "email", "") or ""),
            (_PHONE,      profile.phone or ""),
            (_CITY,       profile.city  or ""),
        ]:
            if not val:
                continue
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                if not (await inp.input_value()).strip():
                    await inp.fill(val)
                    await random_delay(0.3, 0.6)

        if await page.locator(_COUNTRY).is_visible(timeout=1500):
            try:
                await page.locator(_COUNTRY).first.select_option(label="India")
            except Exception:
                pass
            await random_delay(0.3, 0.5)

    # ── My Experience ─────────────────────────────────────────────────────────

    async def _fill_my_experience(self, page: Page, profile, job: dict) -> None:
        if await page.locator(_COVER_LETTER).is_visible(timeout=2000):
            cover = self._generate_cover_letter(job)
            if cover:
                self._last_cover_letter = cover
                await page.locator(_COVER_LETTER).first.fill(cover[:3000])
                await random_delay(0.5, 1.0)

        employer_sel = 'input[id*="employer"], input[id*="company"], input[name*="employer"]'
        if await page.locator(employer_sel).is_visible(timeout=1500):
            val = getattr(profile, "current_employer", "") or ""
            if val:
                await page.locator(employer_sel).first.fill(val)
                await random_delay(0.3, 0.5)

        title_sel = 'input[id*="jobTitle"], input[id*="title"], input[name*="title"]'
        if await page.locator(title_sel).is_visible(timeout=1500):
            val = getattr(profile, "current_title", "") or ""
            if val:
                await page.locator(title_sel).first.fill(val)
                await random_delay(0.3, 0.5)

    # ── Education ─────────────────────────────────────────────────────────────

    async def _fill_education(self, page: Page, profile) -> None:
        degree_sel = 'select[id*="educationLevel"], select[id*="degree"], select[name*="degree"]'
        if await page.locator(degree_sel).is_visible(timeout=1500):
            for label in ["Bachelor", "B.Tech", "Undergraduate", "Bachelor's Degree"]:
                try:
                    await page.locator(degree_sel).first.select_option(label=label)
                    break
                except Exception:
                    continue
            await random_delay(0.3, 0.5)

        school_sel = 'input[id*="school"], input[id*="institution"], input[name*="school"]'
        if await page.locator(school_sel).is_visible(timeout=1500):
            school = getattr(profile, "education_institution", "") or ""
            if school:
                await page.locator(school_sel).first.fill(school)
                await random_delay(0.3, 0.5)

    # ── Resume upload ─────────────────────────────────────────────────────────

    async def _upload_resume_taleo(self, page: Page, job: dict) -> None:
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[Taleo] No resume file found")
            return

        file_input = page.locator(_RESUME_INPUT).first
        if await file_input.is_visible(timeout=2000):
            try:
                await file_input.set_input_files(resume_path)
                await random_delay(2, 3)
                print(f"[Taleo] Resume uploaded: {resume_path}")
                return
            except Exception:
                pass

        for sel in _RESUME_ATTACH.split(", "):
            btn = page.locator(sel.strip()).first
            if await btn.is_visible(timeout=2000):
                try:
                    async with page.expect_file_chooser(timeout=5000) as fc_info:
                        await btn.click()
                    fc = await fc_info.value
                    await fc.set_files(resume_path)
                    await random_delay(2, 3)
                    print(f"[Taleo] Resume uploaded via chooser: {resume_path}")
                    return
                except Exception:
                    pass

        print("[Taleo] Could not upload resume")

    # ── Screening questions ───────────────────────────────────────────────────

    async def _fill_questions(self, page: Page, job: dict, profile) -> None:
        blocks = await page.locator(
            ".screening-question, .OraQuestion, .form-group, tr[class*='question']"
        ).all()
        for block in blocks:
            try:
                label_el = block.locator("label, td.label, .question-label").first
                label    = (await label_el.inner_text()).strip().lower() if await label_el.is_visible(timeout=500) else ""
                answer   = self._smart_answer(label, profile)

                radio_yes = block.locator('input[type="radio"][value="Yes"], label:has-text("Yes")')
                radio_no  = block.locator('input[type="radio"][value="No"],  label:has-text("No")')
                if await radio_yes.is_visible(timeout=500):
                    await (radio_yes if answer == "yes" else radio_no).first.click()
                    await random_delay(0.3, 0.5)
                    continue

                select_el = block.locator("select").first
                if await select_el.is_visible(timeout=500) and answer:
                    try:
                        await select_el.select_option(label=answer)
                    except Exception:
                        pass
                    continue

                text_el = block.locator('input[type="text"], textarea').first
                if await text_el.is_visible(timeout=500):
                    text_answer = answer or await answer_question_llm(label, "text", None, job, profile)
                    if text_answer:
                        await text_el.fill(str(text_answer))
                    await random_delay(0.3, 0.5)

            except Exception:
                continue

    def _smart_answer(self, label: str, profile) -> str:
        if _RE_WORK_AUTH.search(label):
            return "yes"
        if _RE_VISA.search(label):
            return "no"
        if _RE_AGE.search(label):
            return "yes"
        if _RE_RELOCATE.search(label):
            return "yes" if getattr(profile, "willing_to_relocate", True) else "no"
        if _RE_EXP_YEARS.search(label):
            return str(getattr(profile, "total_years_exp", 2))
        if _RE_SALARY.search(label):
            return str(getattr(profile, "expected_ctc_lpa", "") or "")
        if _RE_LINKEDIN.search(label):
            return getattr(profile, "linkedin_url", "") or ""
        if _RE_NOTICE.search(label):
            return f"{getattr(profile, 'notice_period_days', 30)} days"
        return ""

    # ── Submit ────────────────────────────────────────────────────────────────

    async def _submit_application(self, page: Page, job: dict) -> bool:
        await random_delay(1, 2)
        submitted = False
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                submitted = True
                await page.wait_for_load_state("networkidle")
                await random_delay(3, 5)
                break

        if not submitted:
            print("[Taleo] Submit button not found")
            return False

        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=7000):
                print(f"[Taleo] Applied: {job.get('title')}")
                return True

        if any(k in page.url.lower() for k in ["thank", "success", "confirm", "complete"]):
            print(f"[Taleo] Applied (URL signal): {job.get('title')}")
            return True

        print(f"[Taleo] Submission result unclear: {job.get('title')}")
        return False
