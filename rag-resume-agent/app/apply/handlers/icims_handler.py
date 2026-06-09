# Handles iCIMS ATS apply flow.
#
# Flow:
#   1. Launch persistent browser per tenant (data/icims_profiles/<tenant>/)
#   2. Navigate to job URL → click Apply Now
#   3. Login (create account if first visit)
#   4. Multi-step wizard: Contact → Experience → Education → Resume → Questions → Review
#   5. Submit
#
# Credentials: account_store.get_email("icims") / get_password("icims")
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

# ── Profile storage ───────────────────────────────────────────────────────────
_PROFILE_BASE = "data/icims_profiles"

# ── Login / Account creation ──────────────────────────────────────────────────
_EMAIL_INPUT   = 'input#icims_username, input[name="email"], input[type="email"]'
_PASS_INPUT    = 'input#icims_password, input[name="password"], input[type="password"]'
_LOGIN_BTN     = 'button:has-text("Log In"), button:has-text("Sign In"), input[value="Log In"]'
_CREATE_LINK   = 'a:has-text("Create Account"), a:has-text("Register"), a[id*="create"]'
_LOGGED_IN     = '.iCIMS_LogoutLink, a:has-text("Log Out"), .user-nav .username'
_CONFIRM_PASS  = 'input[id*="confirmPassword"], input[name*="confirmPassword"]'

# ── Apply button ──────────────────────────────────────────────────────────────
_APPLY_BTN = [
    'a.iCIMS_Anchor[title*="Apply"]',
    '#iCIMS_Header_Job_Apply_Button',
    'a:has-text("Apply Now")',
    'a:has-text("Apply for this job")',
    '.iCIMS_Button:has-text("Apply")',
    'button:has-text("Apply")',
]

_ALREADY_APPLIED = [
    'span:has-text("Already Applied")',
    '.iCIMS_AlreadyApplied',
    'div:has-text("You have already applied")',
]

# ── Wizard navigation ─────────────────────────────────────────────────────────
_NEXT_BTN = [
    'input[value="Next >"]',
    'button:has-text("Next")',
    'a:has-text("Next")',
    '.iCIMS_Button:has-text("Next")',
    'input[value="Continue"]',
]
_SUBMIT_BTN = [
    'input[value="Submit"]',
    'button:has-text("Submit")',
    'input[value="Apply"]',
    '.iCIMS_SubmitButton',
]

# ── Contact info ──────────────────────────────────────────────────────────────
_FIRST_NAME = 'input[id*="firstName"], input[name*="firstName"], input[placeholder*="First Name"]'
_LAST_NAME  = 'input[id*="lastName"],  input[name*="lastName"],  input[placeholder*="Last Name"]'
_PHONE      = 'input[id*="phone"],     input[name*="phone"],     input[placeholder*="Phone"]'
_CITY       = 'input[id*="city"],      input[name*="city"],      input[placeholder*="City"]'
_COUNTRY    = 'select[id*="country"],  select[name*="country"]'

# ── Resume / Cover letter ─────────────────────────────────────────────────────
_RESUME_INPUT  = 'input[type="file"]'
_RESUME_ATTACH = 'a:has-text("Attach Resume"), button:has-text("Upload Resume"), .iCIMS_FileUpload'
_COVER_LETTER  = 'textarea[id*="coverLetter"], textarea[name*="coverLetter"]'

# ── Success signals ───────────────────────────────────────────────────────────
_SUCCESS = [
    'div:has-text("Application Submitted")',
    'div:has-text("Thank you for applying")',
    'h1:has-text("Application Complete")',
    '.iCIMS_SuccessMessage',
    'div:has-text("successfully submitted")',
]

# ── Question label → answer regex ─────────────────────────────────────────────
_RE_WORK_AUTH  = re.compile(r"authorized|eligible|right to work|work in", re.I)
_RE_VISA       = re.compile(r"require.*sponsor|visa sponsor|need.*visa",   re.I)
_RE_RELOCATE   = re.compile(r"relocat",                                    re.I)
_RE_EXP_YEARS  = re.compile(r"years.*experience|experience.*years",        re.I)
_RE_SALARY     = re.compile(r"salary|compensation|ctc",                    re.I)
_RE_LINKEDIN   = re.compile(r"linkedin",                                   re.I)
_RE_GITHUB     = re.compile(r"github|portfolio|website",                   re.I)
_RE_NOTICE     = re.compile(r"notice period|available.*start",             re.I)


def _extract_tenant(url: str) -> str:
    m = re.search(r"(?:https?://)?([^/]+)\.icims\.com", url, re.IGNORECASE)
    return m.group(1) if m else "default"


def _safe_dir(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", name)


class IcimsHandler(BaseHandler):
    ats_type = "icims"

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
                print(f"[iCIMS] Already applied: {job.get('title')}")
                return True

        clicked = False
        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                clicked = True
                print("[iCIMS] Clicked Apply Now")
                break
        if not clicked:
            print(f"[iCIMS] No Apply button found: {link}")
            return False

        await page.wait_for_load_state("networkidle")
        await random_delay(2, 3)

        if await self._needs_login(page):
            if not await self._ensure_logged_in(page):
                print("[iCIMS] Login failed — skipping")
                return False
            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)

        return await self._run_wizard(page, job, profile)

    # ── Login / Account ───────────────────────────────────────────────────────

    async def _needs_login(self, page: Page) -> bool:
        for sel in [_EMAIL_INPUT, 'form[id*="login"]', 'div[id*="LoginWidget"]']:
            if await page.locator(sel).is_visible(timeout=2000):
                return True
        return False

    async def _ensure_logged_in(self, page: Page) -> bool:
        email    = get_email("icims")
        password = get_password("icims")
        if not email or not password:
            print("[iCIMS] No credentials in account store")
            return False

        print("[iCIMS] Logging in...")
        try:
            await page.locator(_EMAIL_INPUT).first.fill(email)
            await random_delay(0.3, 0.7)
            await page.locator(_PASS_INPUT).first.fill(password)
            await random_delay(0.3, 0.7)

            for sel in _LOGIN_BTN.split(", "):
                btn = page.locator(sel.strip()).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    break

            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)

            if await page.locator(_LOGGED_IN).is_visible(timeout=4000):
                print("[iCIMS] Logged in")
                return True

            # Login failed — account may not exist yet
            print("[iCIMS] Login unsuccessful — trying account creation")
            return await self._create_account(page, email, password)

        except Exception as e:
            print(f"[iCIMS] Login error: {e}")
            return False

    async def _create_account(self, page: Page, email: str, password: str) -> bool:
        profile = get_candidate_profile()
        try:
            create_link = page.locator(_CREATE_LINK).first
            if not await create_link.is_visible(timeout=3000):
                print("[iCIMS] No create account link found")
                return False

            await create_link.click()
            await page.wait_for_load_state("networkidle")
            await random_delay(1.5, 2.5)

            parts = (profile.full_name or "").split(" ", 1)
            first, last = parts[0], (parts[1] if len(parts) > 1 else "")

            for sel, val in [
                (_FIRST_NAME,  first),
                (_LAST_NAME,   last),
                (_EMAIL_INPUT, email),
                (_PASS_INPUT,  password),
            ]:
                inp = page.locator(sel).first
                if await inp.is_visible(timeout=2000):
                    await inp.fill(val)
                    await random_delay(0.3, 0.6)

            if await page.locator(_CONFIRM_PASS).is_visible(timeout=2000):
                await page.locator(_CONFIRM_PASS).first.fill(password)
                await random_delay(0.3, 0.5)

            for sel in [
                'button:has-text("Create Account")',
                'input[value="Create Account"]',
                'button:has-text("Register")',
                'input[type="submit"]',
            ]:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    break

            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)
            print("[iCIMS] Account created")
            return True

        except Exception as e:
            print(f"[iCIMS] Account creation error: {e}")
            return False

    # ── Wizard ────────────────────────────────────────────────────────────────

    async def _run_wizard(self, page: Page, job: dict, profile) -> bool:
        for _step in range(10):
            await random_delay(1, 2)
            page_text = (await page.inner_text("body")).lower()

            if any(k in page_text for k in ["contact information", "personal information", "my information"]):
                await self._fill_contact(page, profile)
            elif any(k in page_text for k in ["work experience", "employment history"]):
                await self._fill_experience(page, profile)
            elif "education" in page_text:
                await self._fill_education(page, profile)
            elif any(k in page_text for k in ["resume", "attachment", "upload"]):
                await self._upload_resume_icims(page, job)
            elif any(k in page_text for k in ["screening question", "additional question"]):
                await self._fill_questions(page, job, profile)
            elif any(k in page_text for k in ["review", "confirm", "summary"]):
                return await self._submit_application(page, job)

            for sel in _SUCCESS:
                if await page.locator(sel).is_visible(timeout=2000):
                    print(f"[iCIMS] Applied: {job.get('title')}")
                    return True

            next_clicked = False
            for sel in _NEXT_BTN:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    next_clicked = True
                    await page.wait_for_load_state("networkidle")
                    break
            if not next_clicked:
                return await self._submit_application(page, job)

        print("[iCIMS] Wizard exceeded max steps")
        return False

    # ── Contact page ──────────────────────────────────────────────────────────

    async def _fill_contact(self, page: Page, profile) -> None:
        parts = (profile.full_name or "").split(" ", 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")

        for sel, val in [
            (_FIRST_NAME, first),
            (_LAST_NAME,  last),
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

    # ── Experience page ───────────────────────────────────────────────────────

    async def _fill_experience(self, page: Page, profile) -> None:
        summary_sel = 'textarea[id*="experience"], textarea[name*="experience"]'
        if await page.locator(summary_sel).is_visible(timeout=2000):
            exp = getattr(profile, "experience_summary", "") or ""
            if exp:
                await page.locator(summary_sel).first.fill(exp[:2000])
                await random_delay(0.5, 1.0)

        years_sel = 'input[id*="yearsExperience"], select[id*="yearsExperience"]'
        if await page.locator(years_sel).is_visible(timeout=1500):
            val = str(getattr(profile, "total_years_exp", 2))
            try:
                await page.locator(years_sel).first.select_option(label=val)
            except Exception:
                try:
                    await page.locator(years_sel).first.fill(val)
                except Exception:
                    pass

    # ── Education page ────────────────────────────────────────────────────────

    async def _fill_education(self, page: Page, profile) -> None:
        degree_sel = 'select[id*="educationLevel"], select[id*="degree"]'
        if await page.locator(degree_sel).is_visible(timeout=1500):
            for label in ["Bachelor", "B.Tech", "B.E", "Undergraduate"]:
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

    # ── Resume / CL upload ────────────────────────────────────────────────────

    async def _upload_resume_icims(self, page: Page, job: dict) -> None:
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[iCIMS] No resume file found")
            return

        file_input = page.locator(_RESUME_INPUT).first
        if await file_input.is_visible(timeout=2000):
            try:
                await file_input.set_input_files(resume_path)
                await random_delay(2, 3)
                print(f"[iCIMS] Resume uploaded: {resume_path}")
            except Exception:
                pass
        else:
            for sel in _RESUME_ATTACH.split(", "):
                btn = page.locator(sel.strip()).first
                if await btn.is_visible(timeout=2000):
                    try:
                        async with page.expect_file_chooser(timeout=5000) as fc_info:
                            await btn.click()
                        fc = await fc_info.value
                        await fc.set_files(resume_path)
                        await random_delay(2, 3)
                        print(f"[iCIMS] Resume uploaded via chooser: {resume_path}")
                    except Exception:
                        pass
                    break

        if await page.locator(_COVER_LETTER).is_visible(timeout=2000):
            cover = self._generate_cover_letter(job)
            if cover:
                self._last_cover_letter = cover
                await page.locator(_COVER_LETTER).first.fill(cover[:3000])
                await random_delay(0.5, 1.0)

    # ── Screening questions ───────────────────────────────────────────────────

    async def _fill_questions(self, page: Page, job: dict, profile) -> None:
        blocks = await page.locator(".iCIMS_Question, .screening-question, .form-group").all()
        for block in blocks:
            try:
                label_el = block.locator("label, .question-text, span").first
                label = (await label_el.inner_text()).strip().lower() if await label_el.is_visible(timeout=500) else ""
                answer   = self._smart_answer(label, profile)

                radio_yes = block.locator('input[type="radio"][value="Yes"], label:has-text("Yes")')
                radio_no  = block.locator('input[type="radio"][value="No"],  label:has-text("No")')
                if await radio_yes.is_visible(timeout=500):
                    await (radio_yes if answer == "yes" else radio_no).first.click()
                    await random_delay(0.3, 0.6)
                    continue

                select_el = block.locator("select").first
                if await select_el.is_visible(timeout=500) and answer:
                    try:
                        await select_el.select_option(label=answer)
                    except Exception:
                        pass
                    await random_delay(0.3, 0.5)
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
        if _RE_RELOCATE.search(label):
            return "yes" if getattr(profile, "willing_to_relocate", True) else "no"
        if _RE_EXP_YEARS.search(label):
            return str(getattr(profile, "total_years_exp", 2))
        if _RE_SALARY.search(label):
            return str(getattr(profile, "expected_ctc_lpa", "") or "")
        if _RE_LINKEDIN.search(label):
            return getattr(profile, "linkedin_url", "") or ""
        if _RE_GITHUB.search(label):
            return getattr(profile, "github_url", "") or getattr(profile, "portfolio_url", "") or ""
        if _RE_NOTICE.search(label):
            return f"{getattr(profile, 'notice_period_days', 30)} days"
        return ""

    # ── Submit ────────────────────────────────────────────────────────────────

    async def _submit_application(self, page: Page, job: dict) -> bool:
        await random_delay(1, 2)
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_load_state("networkidle")
                await random_delay(3, 5)
                break

        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=6000):
                print(f"[iCIMS] Applied: {job.get('title')}")
                return True

        if any(k in page.url for k in ["success", "confirmation", "thank"]):
            print(f"[iCIMS] Applied (URL signal): {job.get('title')}")
            return True

        print(f"[iCIMS] Submission result unclear: {job.get('title')}")
        return False
