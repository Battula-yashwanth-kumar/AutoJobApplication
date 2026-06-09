# Handles Workday ATS — the most common enterprise ATS.
#
# Architecture:
#   - Each company runs its own Workday "tenant" (different subdomain)
#   - One persistent browser profile per tenant stored in data/workday_profiles/<tenant>/
#   - First visit: creates account → email verification → session saved to profile
#   - Subsequent visits: session reused from persistent profile, re-login only on expiry
#   - OTP/verification emails handled via email_otp.py (reuses Gmail OAuth)
#   - Multi-page wizard: My Information → My Experience → Questions → Review → Submit
#
# All personal data comes from candidate_profile.py (RAG knowledge base).
# Credentials come from account_store.py (DB-encrypted, env-var fallback).

import asyncio
import os
import re
import random
from typing import Optional
from urllib.parse import urlparse

from playwright.async_api import Page, BrowserContext, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile, CandidateProfile
from app.apply.account_store import get_email, get_password
from app.apply.email_otp import (
    async_wait_for_otp,
    async_wait_for_verification_link,
    click_verification_link,
)
from app.linkedin.browser import random_delay
from app.apply.question_answerer import answer_question_llm

# ── Config ────────────────────────────────────────────────────────────────────

_PROFILES_BASE = "data/workday_profiles"
_WORKDAY_DOMAIN = "myworkdayjobs.com"

# ── Selectors ─────────────────────────────────────────────────────────────────

# Auth
_EMAIL_INPUT         = 'input[data-automation-id="email"]'
_PASS_INPUT          = 'input[data-automation-id="password"]'
_SIGN_IN_BTN         = 'button[data-automation-id="signInSubmitButton"]'
_CREATE_ACCOUNT_LINK = '[data-automation-id="createAccount"]'
_CREATE_FIRST        = 'input[data-automation-id="firstName"]'
_CREATE_LAST         = 'input[data-automation-id="lastName"]'
_CREATE_VERIFY_PASS  = 'input[data-automation-id="verifyPassword"]'
_CREATE_SUBMIT       = 'button[data-automation-id="createAccountSubmitButton"]'
_SIGN_IN_LINK        = '[data-automation-id="signIn"], a:has-text("Sign In")'

# OTP
_OTP_INPUT      = 'input[data-automation-id="verificationCode"]'
_OTP_VERIFY_BTN = 'button[data-automation-id="verifyButton"]'
_OTP_RESEND_BTN = 'button[data-automation-id="resendButton"]'

# Job page
_APPLY_BTNS = [
    'a[data-automation-id="applyNowButton"]',
    'button[data-automation-id="apply"]',
    'button[aria-label*="Apply Now"]',
    'a.gwt-Anchor:has-text("Apply")',
]
_ALREADY_APPLIED = [
    'button[data-automation-id="withdrawJobApplicationButton"]',
    'button[data-automation-id="updateApplicationButton"]',
    'span:has-text("Application Submitted")',
    'p:has-text("already applied")',
]

# Wizard navigation
_NEXT_BTN    = 'button[data-automation-id="bottom-navigation-next-btn"]'
_SUBMIT_BTNS = [
    'button[data-automation-id="bottom-navigation-next-btn"]',   # text changes to "Submit" on last page
    'button:has-text("Submit My Application")',
    'button[data-automation-id="submit"]',
]

# My Information — core fields
_LEGAL_FIRST = 'input[data-automation-id="legalNameSection_firstName"]'
_LEGAL_LAST  = 'input[data-automation-id="legalNameSection_lastName"]'
_PHONE_FIELD = 'input[data-automation-id="phone"]'
_ADDR_CITY   = 'input[data-automation-id="addressSection_city"]'
_ADDR_STATE  = 'input[data-automation-id="addressSection_stateProvince"]'
_ADDR_POSTAL = 'input[data-automation-id="addressSection_postalCode"]'

# Resume
_RESUME_INPUTS = [
    'input[data-automation-id="file-upload-input-ref"]',
    'input[type="file"][accept*="pdf"]',
    'input[type="file"]',
]

# Success
_SUCCESS_SIGNALS = [
    '[data-automation-id="confirmation-page"]',
    'h2:has-text("Thank You")',
    'h1:has-text("Submitted")',
    'p:has-text("successfully submitted")',
    'span:has-text("Application Submitted")',
    'div:has-text("Thank you for applying")',
]

# ── Day 17: additional selectors ──────────────────────────────────────────────

# Start page — "How would you like to apply?"
_START_UPLOAD_LABELS = [
    'label:has-text("Upload")',
    'label:has-text("Resume/CV")',
    '[data-automation-id*="uploadResume"] label',
]
_START_CONTINUE_BTNS = [
    'button[data-automation-id="continue"]',
    'button:has-text("Continue")',
]

# Post-upload resume parse confirmation
_RESUME_CONFIRM_BTNS = [
    'button[data-automation-id="confirm"]',
    'button:has-text("Confirm")',
    'button:has-text("Use Parsed Data")',
    'button:has-text("Accept")',
]

# Work Experience section
_WX_SECTION   = '[data-automation-id*="workExperience"]'
_WX_ADD_BTNS  = [
    '[data-automation-id*="workExperience"] button:has-text("Add")',
    'button[aria-label*="Add Work Experience"]',
    'button:has-text("Add Work Experience")',
]
_WX_TITLE     = 'input[data-automation-id="jobTitle"]'
_WX_COMPANY   = 'input[data-automation-id="companyName"]'
_WX_CURRENT   = 'input[data-automation-id="currentlyWorkHere"]'
_WX_DESC      = 'textarea[data-automation-id="description"]'
_WX_SAVE_BTNS = ['button[data-automation-id="Save"]', 'button:has-text("Save")']

# Segmented date inputs (inside containers like [data-automation-id="startDate"])
_DATE_MONTH = 'input[data-automation-id="dateSectionMonth-input"]'
_DATE_DAY   = 'input[data-automation-id="dateSectionDay-input"]'
_DATE_YEAR  = 'input[data-automation-id="dateSectionYear-input"]'

# Education section
_ED_SECTION  = '[data-automation-id*="education"]'
_ED_ADD_BTNS = [
    '[data-automation-id*="education"] button:has-text("Add")',
    'button[aria-label*="Add Education"]',
    'button:has-text("Add Education")',
]
_ED_SCHOOL = [
    'input[data-automation-id="schoolName"]',
    'input[data-automation-id="schoolOrUniversity"]',
    'input[placeholder*="School"]',
    'input[placeholder*="University"]',
]
_ED_DEGREE = '[data-automation-id*="degreeType"][aria-haspopup], [data-automation-id*="degree"][aria-haspopup]'
_ED_FIELD  = [
    'input[data-automation-id="fieldOfStudy"]',
    'input[placeholder*="Field of Study"]',
]
_ED_GPA      = 'input[data-automation-id="GPA"], input[placeholder*="GPA"]'
_ED_SAVE_BTNS = ['button[data-automation-id="Save"]', 'button:has-text("Save")']

# Cover letter (dedicated section, separate from resume)
_CL_TEXTAREAS = [
    'textarea[data-automation-id*="coverLetter"]',
    'div[data-automation-id*="coverLetter"] textarea',
    'textarea[placeholder*="cover letter"]',
]
_CL_UPLOAD_INPUTS = [
    'section:has-text("Cover Letter") input[data-automation-id="file-upload-input-ref"]',
    '[data-automation-id="coverLetterSection"] input[type="file"]',
]

# Validation errors
_ERR_SELECTORS = [
    '[data-automation-id*="errorMessage"]',
    '.WDNG-field-error',
    '.wd-field-error',
]

# Confirm dialog on final submit
_CONFIRM_DIALOG_SUBMIT = [
    'button[data-automation-id="confirmButton"]',
    'div[role="dialog"] button:has-text("Submit")',
    'div[role="dialog"] button:has-text("Yes")',
]


# ── Question classifiers (label text → answer logic) ──────────────────────────

_RE_WORK_AUTH   = re.compile(r"authorized|eligible|legally\s+allow|right\s+to\s+work", re.I)
_RE_VISA        = re.compile(r"sponsor|require.*visa|need.*work\s+permit|future.*sponsor", re.I)
_RE_NOTICE      = re.compile(r"start\s+date|available|notice\s+period|earliest.*start|when\s+can\s+you", re.I)
_RE_HEAR        = re.compile(r"hear\s+about|find\s+this\s+job|learn\s+about|source\s+of", re.I)
_RE_SALARY      = re.compile(r"expected\s+salary|desired\s+comp|salary\s+expect|expected\s+ctc", re.I)
_RE_EXP_YEARS   = re.compile(r"years?\s+of\s+(relevant\s+)?exp|how\s+many\s+years", re.I)
_RE_RELOCATE    = re.compile(r"reloc|willing\s+to\s+move|open\s+to\s+relocat", re.I)
_RE_REMOTE      = re.compile(r"remote|work\s+from\s+home|hybrid", re.I)
_RE_GENDER      = re.compile(r"\bgender\b|\bsex\b", re.I)
_RE_ETHNICITY   = re.compile(r"ethnic|race|racial|hispanic|latin", re.I)
_RE_DISABILITY  = re.compile(r"disabilit|differently.?abled|handicap", re.I)
_RE_VETERAN     = re.compile(r"veteran|military\s+service|armed\s+forces", re.I)
_RE_LINKEDIN    = re.compile(r"linkedin|profile\s+url", re.I)
_RE_WEBSITE     = re.compile(r"website|portfolio|github|personal\s+url", re.I)
_RE_COVER       = re.compile(r"cover\s+letter|personal\s+statement|why\s+(do\s+you\s+want|this\s+role)", re.I)

# Dropdown option for "How did you hear about us?"
_HEAR_PREFERENCES = ["Online Job Board", "Job Board", "LinkedIn", "Indeed", "Internet Search", "Online"]

# ── Helpers ───────────────────────────────────────────────────────────────────

def _extract_tenant(url: str) -> str:
    """
    'https://amazon.wd5.myworkdayjobs.com/en-US/...' → 'amazon.wd5'
    Falls back to the full host if pattern doesn't match.
    """
    host = urlparse(url).netloc.lower()
    if _WORKDAY_DOMAIN in host:
        return host.split(f".{_WORKDAY_DOMAIN}")[0]
    return host.replace(".", "_")


def _safe_tenant_dir(tenant: str) -> str:
    """Sanitise tenant string for use as a directory name."""
    return re.sub(r"[^\w\-]", "_", tenant)


def _name_parts(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split()
    if len(parts) >= 2:
        return parts[0], " ".join(parts[1:])
    return full_name, ""


def _notice_date_str(days: int) -> str:
    """Return 'MM/DD/YYYY' availability date from notice period days."""
    from datetime import datetime, timedelta
    target = datetime.now() + timedelta(days=days)
    return target.strftime("%m/%d/%Y")

def _parse_education_string(edu: str) -> tuple[str, str, str]:
    """
    Parse 'B.Tech Computer Science from VIT University'
    → (workday_degree_option, field_of_study, school_name)
    """
    edu_lower = edu.lower()

    # Degree option (must match Workday listbox text)
    degree = "Bachelor's Degree"
    if any(k in edu_lower for k in ["phd", "doctorate", "d.phil"]):
        degree = "Doctorate"
    elif any(k in edu_lower for k in ["m.tech", "mtech", "m.e.", "master", "mba", "mca", "m.sc", "msc"]):
        degree = "Master's Degree"
    elif any(k in edu_lower for k in ["b.tech", "btech", "b.e.", "bachelor", "b.sc", "bsc", "bca", "b.com"]):
        degree = "Bachelor's Degree"
    elif any(k in edu_lower for k in ["diploma", "polytechnic"]):
        degree = "Associate's Degree"
    elif any(k in edu_lower for k in ["12th", "hsc", "high school", "intermediate"]):
        degree = "High School Diploma"

    # School name — text after "from" or "at"
    school = ""
    for sep in [" from ", " at ", " - "]:
        if sep in edu_lower:
            idx = edu_lower.index(sep)
            school = edu[idx + len(sep):].strip()
            school = re.sub(r"\s*\([^)]*\)", "", school).strip()
            break

    # Field of study — strip known degree keywords from before the separator
    field = ""
    for sep in [" from ", " at ", " - "]:
        if sep in edu_lower:
            idx = edu_lower.index(sep)
            raw = edu[:idx].strip()
            for kw in ["B.Tech", "B.E.", "M.Tech", "M.E.", "MBA", "MCA", "B.Sc",
                       "M.Sc", "PhD", "Bachelor of", "Master of", "Diploma in"]:
                raw = re.sub(re.escape(kw), "", raw, flags=re.IGNORECASE).strip(" ,.-")
            field = raw
            break

    if not field:
        field = edu.strip()

    return degree, field, school



# ── Handler ───────────────────────────────────────────────────────────────────

class WorkdayHandler(BaseHandler):
    ats_type = "workday"

    async def apply(self, job: dict) -> bool:
        tenant    = _extract_tenant(job["link"])
        safe_dir  = _safe_tenant_dir(tenant)
        profile_dir = os.path.join(_PROFILES_BASE, safe_dir)
        os.makedirs(profile_dir, exist_ok=True)

        print(f"[Workday] Tenant: {tenant} | Profile: {profile_dir}")

        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=profile_dir,
                headless=True,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 900},
            )
            # Block images/fonts to speed up
            await context.route(
                "**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf}",
                lambda route: route.abort()
            )
            page = await context.new_page()
            try:
                logged_in = await self._ensure_logged_in(page, job["link"], context)
                if not logged_in:
                    print(f"[Workday] Could not authenticate for {tenant} — skipping")
                    return False
                return await self._apply_flow(page, job, context)
            finally:
                await context.close()

    # ── Auth ──────────────────────────────────────────────────────────────────

    async def _ensure_logged_in(
        self, page: Page, job_url: str, context: BrowserContext
    ) -> bool:
        """
        Navigate to the job URL and check if a session exists.
        If not, try sign-in → OTP if needed → create account if sign-in fails.
        Returns True when authenticated.
        """
        await page.goto(job_url, wait_until="domcontentloaded", timeout=30_000)
        await random_delay(2, 3)

        # Already authenticated if the Apply button is visible without a sign-in wall
        if await self._is_apply_visible(page):
            print("[Workday] Session active")
            return True

        # Click "Sign In" if present
        sign_in_el = page.locator(_SIGN_IN_LINK).first
        if await sign_in_el.is_visible(timeout=4_000):
            await sign_in_el.click()
            await random_delay(1, 2)

        email    = get_email("workday")
        password = get_password("workday")

        if not email or not password:
            print("[Workday] No credentials in account_store or env — skipping")
            return False

        # Try sign-in first
        signed_in = await self._do_login(page, email, password)
        if signed_in:
            return True

        # Sign-in failed → attempt account creation (first time on this tenant)
        print("[Workday] Login failed — attempting account creation")
        created = await self._create_account(page, email, password, context)
        return created

    async def _do_login(self, page: Page, email: str, password: str) -> bool:
        """Fill and submit the Workday sign-in form. Returns True on success."""
        try:
            # Email step
            email_el = page.locator(_EMAIL_INPUT).first
            if not await email_el.is_visible(timeout=5_000):
                return False

            await self._fill_field(page, _EMAIL_INPUT, email)
            await random_delay(0.5, 1.0)

            # Some Workday tenants have a separate "Continue" before password appears
            continue_btn = page.locator('button[data-automation-id="continue"]').first
            if await continue_btn.is_visible(timeout=2_000):
                await continue_btn.click()
                await random_delay(1, 2)

            await self._fill_field(page, _PASS_INPUT, password)
            await random_delay(0.5, 1.0)

            sign_in_btn = page.locator(_SIGN_IN_BTN).first
            if await sign_in_btn.is_visible(timeout=3_000):
                await sign_in_btn.click()
            else:
                await page.keyboard.press("Enter")

            await page.wait_for_load_state("networkidle", timeout=15_000)
            await random_delay(2, 3)

            # Handle OTP if Workday challenges us
            if await page.locator(_OTP_INPUT).is_visible(timeout=3_000):
                otp_ok = await self._handle_otp(page)
                if not otp_ok:
                    return False
                await page.wait_for_load_state("networkidle", timeout=10_000)
                await random_delay(1, 2)

            # Verify success: no longer on login/auth page
            if "login" in page.url or "auth" in page.url:
                print("[Workday] Login appears to have failed")
                return False

            print("[Workday] Signed in successfully")
            return True

        except Exception as e:
            print(f"[Workday] _do_login error: {e}")
            return False

    async def _create_account(
        self, page: Page, email: str, password: str, context: BrowserContext
    ) -> bool:
        """
        Creates a Workday account on this tenant.
        Flow: click Create Account → fill form → handle email verification → return True.
        """
        try:
            create_link = page.locator(_CREATE_ACCOUNT_LINK).first
            if not await create_link.is_visible(timeout=5_000):
                # Navigate to sign-in page explicitly and look again
                parsed  = urlparse(page.url)
                base    = f"{parsed.scheme}://{parsed.netloc}"
                await page.goto(f"{base}/signin", wait_until="domcontentloaded")
                await random_delay(1, 2)
                create_link = page.locator(_CREATE_ACCOUNT_LINK).first
                if not await create_link.is_visible(timeout=5_000):
                    print("[Workday] Create Account link not found")
                    return False

            await create_link.click()
            await random_delay(1, 2)

            profile  = get_candidate_profile()
            first, last = _name_parts(profile.name or email.split("@")[0])

            await self._fill_field(page, _CREATE_FIRST, first)
            await random_delay(0.3, 0.7)
            await self._fill_field(page, _CREATE_LAST, last)
            await random_delay(0.3, 0.7)
            await self._fill_field(page, _EMAIL_INPUT, email)
            await random_delay(0.3, 0.7)
            await self._fill_field(page, _PASS_INPUT, password)
            await random_delay(0.3, 0.7)
            await self._fill_field(page, _CREATE_VERIFY_PASS, password)
            await random_delay(0.5, 1.0)

            submit_btn = page.locator(_CREATE_SUBMIT).first
            if await submit_btn.is_visible(timeout=3_000):
                await submit_btn.click()
            else:
                await page.keyboard.press("Enter")

            await random_delay(2, 4)

            # Case 1: OTP code on-screen
            if await page.locator(_OTP_INPUT).is_visible(timeout=4_000):
                ok = await self._handle_otp(page)
                if not ok:
                    return False

            # Case 2: Workday sends a verification email (magic link)
            elif "verify" in page.url or await page.locator(
                'p:has-text("verification email"), p:has-text("check your email")'
            ).is_visible(timeout=3_000):
                print("[Workday] Email verification required — waiting for link...")
                link = await async_wait_for_verification_link(
                    "myworkdayjobs.com", timeout_seconds=120
                )
                if not link:
                    print("[Workday] Verification link timed out")
                    return False
                ok = await click_verification_link(page, link)
                if not ok:
                    return False
                await random_delay(2, 3)

            await page.wait_for_load_state("networkidle", timeout=15_000)
            print("[Workday] Account created and verified")
            return True

        except Exception as e:
            print(f"[Workday] _create_account error: {e}")
            return False

    async def _handle_otp(self, page: Page) -> bool:
        """Wait for OTP email and submit it. Returns True on success."""
        print("[Workday] OTP screen detected — waiting for code via Gmail...")

        # Click Resend if visible (ensures OTP arrives promptly)
        resend = page.locator(_OTP_RESEND_BTN).first
        if await resend.is_visible(timeout=2_000):
            await resend.click()
            await random_delay(1, 2)

        otp = await async_wait_for_otp("myworkdayjobs.com", timeout_seconds=90)
        if not otp:
            print("[Workday] OTP timed out")
            return False

        await self._fill_field(page, _OTP_INPUT, otp)
        await random_delay(0.5, 1.0)

        verify_btn = page.locator(_OTP_VERIFY_BTN).first
        if await verify_btn.is_visible(timeout=3_000):
            await verify_btn.click()
        else:
            await page.keyboard.press("Enter")

        await random_delay(2, 3)
        print("[Workday] OTP submitted")
        return True

    # ── Apply flow ────────────────────────────────────────────────────────────

    async def _is_apply_visible(self, page: Page) -> bool:
        for sel in _APPLY_BTNS:
            if await page.locator(sel).first.is_visible(timeout=2_000):
                return True
        return False

    async def _apply_flow(
        self, page: Page, job: dict, context: BrowserContext
    ) -> bool:
        """Navigate to job, click Apply, run the multi-page wizard."""
        # Navigate back to job (login may have redirected away)
        if page.url != job["link"]:
            await page.goto(job["link"], wait_until="domcontentloaded", timeout=30_000)
            await random_delay(2, 3)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).first.is_visible(timeout=2_000):
                print(f"[Workday] Already applied: {job.get('title')}")
                return True

        # Click Apply button
        clicked = False
        for sel in _APPLY_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3_000):
                await btn.click()
                clicked = True
                break

        if not clicked:
            print(f"[Workday] Apply button not found: {job.get('link')}")
            return False

        await random_delay(2, 4)

        # Workday sometimes opens Apply in a new tab
        if len(context.pages) > 1:
            page = context.pages[-1]
            await page.wait_for_load_state("domcontentloaded")
            await random_delay(1, 2)

        # Handle "Use my profile" popup (autofill from saved profile)
        autofill_btn = page.locator(
            'button[data-automation-id="autofill-btn"], '
            'button:has-text("Autofill")'
        ).first
        if await autofill_btn.is_visible(timeout=3_000):
            await autofill_btn.click()
            await random_delay(1, 2)

        return await self._run_wizard(page, job)

    # ── Wizard ────────────────────────────────────────────────────────────────

       async def _run_wizard(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()
        resume_uploaded = False
        page_count = 0
        max_pages = 15

        while page_count < max_pages:
            page_count += 1
            await random_delay(1.5, 2.5)
            print(f"[Workday] Wizard page {page_count}: {page.url}")

            page_text = (await page.locator("body").inner_text()).lower()

            # Start / how-to-apply
            if "how would you like to apply" in page_text or "upload your resume" in page_text:
                await self._select_apply_method(page)

            # My Information
            elif "my information" in page_text or "legal name" in page_text:
                await self._fill_my_information(page, profile)

            # My Experience (resume + work history + education + CL)
            elif "my experience" in page_text or "work experience" in page_text:
                if not resume_uploaded:
                    resume_uploaded = await self._upload_resume_workday(page)
                    await random_delay(3, 5)  # wait for Workday to parse resume
                await self._fill_my_experience(page, profile, job)

            # Application Questions
            elif "application questions" in page_text or "additional information" in page_text:
                await self._fill_application_questions(page, job, profile)

            # Cover letter as its own page (some tenants)
            elif "cover letter" in page_text and page_count > 2:
                await self._fill_cover_letter_section(page, job)

            # Voluntary Disclosures
            elif "voluntary" in page_text or "self-identify" in page_text:
                await self._skip_voluntary_disclosures(page)

            # Review / Submit
            elif "review" in page_text or ("submit" in page_text and page_count > 3):
                return await self._submit(page, job)

            else:
                await self._fill_application_questions(page, job, profile)

            # ── Navigate ──────────────────────────────────────────────────────
            next_btn = page.locator(_NEXT_BTN).first
            if await next_btn.is_visible(timeout=3_000):
                btn_text = (await next_btn.inner_text()).strip().lower()
                if "submit" in btn_text:
                    return await self._submit_via_btn(page, next_btn, job)
                await next_btn.click()
                await page.wait_for_load_state("networkidle", timeout=15_000)
            else:
                # Try submit buttons (last page may not have _NEXT_BTN)
                navigated = False
                for sel in _SUBMIT_BTNS:
                    btn = page.locator(sel).first
                    if await btn.is_visible(timeout=2_000):
                        btn_text = (await btn.inner_text()).strip().lower()
                        if "submit" in btn_text:
                            return await self._submit_via_btn(page, btn, job)
                        await btn.click()
                        await page.wait_for_load_state("networkidle", timeout=15_000)
                        navigated = True
                        break
                if not navigated:
                    print("[Workday] No navigation button — wizard may be done or stuck")
                    break

        return await self._check_success(page)


    # ── Page fillers ──────────────────────────────────────────────────────────

    async def _fill_my_information(self, page: Page, profile: CandidateProfile):
        first, last = _name_parts(profile.name or "")

        # Legal name (skip if already filled from profile)
        await self._fill_if_empty(page, _LEGAL_FIRST, first)
        await self._fill_if_empty(page, _LEGAL_LAST, last)

        # Phone
        await self._fill_if_empty(page, _PHONE_FIELD, profile.phone or "")

        # Address — city only (Workday usually doesn't need full address for Indian jobs)
        await self._fill_if_empty(page, _ADDR_CITY, profile.city or "")

        # Work authorization radios
        await self._answer_radio_questions(page, profile)

        await random_delay(0.5, 1.0)

    async def _fill_my_experience(
        self, page: Page, profile: CandidateProfile, job: dict
    ):
        """
        Complete My Experience page:
        1. Confirm parsed resume entries (if Workday shows a review step)
        2. Add current work experience if section is empty
        3. Add highest education if section is empty
        4. Fill cover letter section
        """
        await self._handle_resume_parsed(page)

        wx_section = page.locator(_WX_SECTION).first
        if await wx_section.is_visible(timeout=2_000):
            await self._add_work_experience(page, profile)

        ed_section = page.locator(_ED_SECTION).first
        if await ed_section.is_visible(timeout=2_000):
            await self._add_education(page, profile)

        await self._fill_cover_letter_section(page, job)


    async def _fill_application_questions(
        self, page: Page, job: dict, profile: CandidateProfile
    ):
        """
        Generic handler for all Workday question pages.
        Finds every visible form field, classifies the label, and fills it.
        """
        # ── Text inputs / textareas ───────────────────────────────────────────
        inputs = await page.locator(
            'input[data-automation-id]:not([type="file"]):not([type="hidden"]), '
            'textarea[data-automation-id]'
        ).all()

        for inp in inputs:
            try:
                if not await inp.is_visible(timeout=500):
                    continue
                current = await inp.input_value()
                if current.strip():
                    continue   # already filled

                # Find label by aria-labelledby or closest label element
                label_text = await self._get_label(page, inp)
                answer = self._classify_and_answer(label_text, job, profile)
                if not answer:
                    answer = await answer_question_llm(label_text, "text", None, job, profile)
                if answer:
                    await inp.click(click_count=3)
                    await inp.fill(answer)
                    # Dismiss any autocomplete popup
                    await page.keyboard.press("Escape")
                    await random_delay(0.3, 0.7)
            except Exception:
                continue

        # ── Radio groups (Yes/No questions) ───────────────────────────────────
        await self._answer_radio_questions(page, profile)

        # ── Dropdowns (aria-haspopup="listbox") ──────────────────────────────
        await self._answer_dropdowns(page, profile)

    async def _answer_radio_questions(self, page: Page, profile: CandidateProfile):
        """
        Find all radio fieldsets, classify by legend text, select the right option.
        """
        fieldsets = await page.locator("fieldset").all()
        for fs in fieldsets:
            try:
                legend_el = fs.locator("legend").first
                if not await legend_el.is_visible(timeout=500):
                    continue
                legend = (await legend_el.inner_text()).strip()

                answer = self._classify_radio(legend, profile)
                if answer is None:
                    continue

                # Find the radio label matching the answer and click it
                labels = await fs.locator("label").all()
                for lbl in labels:
                    lbl_text = (await lbl.inner_text()).strip().lower()
                    if lbl_text == answer.lower() or lbl_text.startswith(answer.lower()):
                        await lbl.click()
                        await random_delay(0.3, 0.6)
                        break
            except Exception:
                continue

    async def _answer_dropdowns(self, page: Page, profile: CandidateProfile):
        """Handle Workday's custom listbox dropdowns."""
        dropdowns = await page.locator(
            'button[aria-haspopup="listbox"][data-automation-id]'
        ).all()

        for btn in dropdowns:
            try:
                if not await btn.is_visible(timeout=500):
                    continue

                # Skip if already has a value selected
                current_text = (await btn.inner_text()).strip()
                if current_text and current_text.lower() not in ("select one", "select...", "--"):
                    continue

                # Find associated label
                label_text = await self._get_label(page, btn)
                option = self._classify_dropdown(label_text, profile)
                if not option:
                    continue

                await btn.click()
                await random_delay(0.5, 1.0)

                # Find option in listbox
                listbox = page.locator('[role="listbox"]').first
                if await listbox.is_visible(timeout=2_000):
                    options = await listbox.locator('[role="option"]').all()
                    selected = False
                    for opt in options:
                        opt_text = (await opt.inner_text()).strip()
                        if option.lower() in opt_text.lower():
                            await opt.click()
                            selected = True
                            break

                    if not selected and options:
                        # Prefer first non-empty option for unknown dropdowns
                        await options[0].click()

                    await random_delay(0.3, 0.7)
                else:
                    # Close dropdown if listbox didn't appear
                    await page.keyboard.press("Escape")

            except Exception:
                continue

    async def _skip_voluntary_disclosures(self, page: Page):
        """
        On voluntary disclosures page, select "Decline to Answer" / "I choose not to"
        for gender, ethnicity, disability, veteran status.
        """
        decline_patterns = [
            "decline to answer",
            "decline to self-identify",
            "i choose not to",
            "prefer not to say",
            "not disclosed",
        ]
        fieldsets = await page.locator("fieldset").all()
        for fs in fieldsets:
            try:
                labels = await fs.locator("label").all()
                for lbl in labels:
                    lbl_text = (await lbl.inner_text()).strip().lower()
                    if any(p in lbl_text for p in decline_patterns):
                        await lbl.click()
                        await random_delay(0.2, 0.5)
                        break
            except Exception:
                continue

        # Also handle <select> with "decline" options
        selects = await page.locator("select").all()
        for sel in selects:
            try:
                options = await sel.locator("option").all()
                for opt in options:
                    opt_text = (await opt.inner_text()).strip().lower()
                    if any(p in opt_text for p in decline_patterns):
                        value = await opt.get_attribute("value")
                        await sel.select_option(value=value)
                        break
            except Exception:
                continue

    async def _upload_resume_workday(self, page: Page) -> bool:
        """Upload resume to Workday's file-upload widget."""
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[Workday] No resume in temp/ — skipping upload")
            return False

        for sel in _RESUME_INPUTS:
            try:
                inp = page.locator(sel).first
                if await inp.is_visible(timeout=2_000):
                    await inp.set_input_files(resume_path)
                    await random_delay(2, 4)   # wait for upload + parse
                    print(f"[Workday] Resume uploaded: {resume_path}")
                    return True
            except Exception:
                continue

        # Try clicking upload button then handling file chooser
        try:
            upload_btn = page.locator(
                'button[data-automation-id*="upload"], '
                'label[data-automation-id*="upload"]'
            ).first
            if await upload_btn.is_visible(timeout=2_000):
                async with page.expect_file_chooser() as fc_info:
                    await upload_btn.click()
                file_chooser = await fc_info.value
                await file_chooser.set_files(resume_path)
                await random_delay(2, 4)
                print(f"[Workday] Resume uploaded via file chooser: {resume_path}")
                return True
        except Exception as e:
            print(f"[Workday] Resume upload fallback failed: {e}")

        return False

    # ── Submit ────────────────────────────────────────────────────────────────

    async def _submit(self, page: Page, job: dict) -> bool:
        """Click the final Submit button and confirm success."""
        for sel in _SUBMIT_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3_000):
                return await self._submit_via_btn(page, btn, job)
        print("[Workday] Submit button not found on review page")
        return False

    async def _submit_via_btn(self, page: Page, btn, job: dict) -> bool:
        await random_delay(1.0, 2.0)

        # Warn about any outstanding validation errors (don't block)
        errors = await self._check_and_fix_errors(page)
        if errors:
            print(f"[Workday] {errors} validation error(s) before submit — proceeding anyway")

        await btn.click()
        await random_delay(1, 2)

        # Handle "Are you sure you want to submit?" confirm dialog
        for sel in _CONFIRM_DIALOG_SUBMIT:
            confirm_btn = page.locator(sel).first
            try:
                if await confirm_btn.is_visible(timeout=3_000):
                    await confirm_btn.click()
                    print("[Workday] Dismissed submission confirm dialog")
                    break
            except Exception:
                continue

        await page.wait_for_load_state("networkidle", timeout=20_000)
        await random_delay(2, 3)
        return await self._check_success(page)


    async def _check_success(self, page: Page) -> bool:
        for sel in _SUCCESS_SIGNALS:
            if await page.locator(sel).first.is_visible(timeout=5_000):
                print("[Workday] Application submitted successfully")
                return True
        print("[Workday] Success signal not detected — result unclear")
        return False

    # ── Classification helpers ────────────────────────────────────────────────

    async def _get_label(self, page: Page, element) -> str:
        """
        Retrieve the visible label text for a form element.
        Tries aria-labelledby → aria-label → closest label → placeholder.
        """
        try:
            labelledby = await element.get_attribute("aria-labelledby")
            if labelledby:
                label_el = page.locator(f"#{labelledby.split()[0]}").first
                if await label_el.is_visible(timeout=500):
                    return (await label_el.inner_text()).strip()
        except Exception:
            pass
        try:
            aria_label = await element.get_attribute("aria-label")
            if aria_label:
                return aria_label.strip()
        except Exception:
            pass
        try:
            placeholder = await element.get_attribute("placeholder")
            if placeholder:
                return placeholder.strip()
        except Exception:
            pass
        return ""

    def _classify_and_answer(
        self, label: str, job: dict, profile: CandidateProfile
    ) -> Optional[str]:
        """Map a label string to the answer string for text/textarea inputs."""
        if not label:
            return None

        if _RE_NOTICE.search(label):
            if profile.notice_period_days == 0:
                return "Immediately"
            return _notice_date_str(profile.notice_period_days)

        if _RE_SALARY.search(label):
            if profile.expected_ctc_lpa:
                return str(int(profile.expected_ctc_lpa * 100_000))   # convert LPA → annual INR
            return ""

        if _RE_EXP_YEARS.search(label):
            return str(int(profile.total_experience_years or 0))

        if _RE_LINKEDIN.search(label):
            return profile.linkedin_url or ""

        if _RE_WEBSITE.search(label):
            return profile.portfolio_url or profile.github_url or ""

        if _RE_COVER.search(label):
            # Cover letter textarea — generate on first encounter
            if not self._last_cover_letter:
                from app.apply.cover_letter import generate_cover_letter
                self._last_cover_letter = generate_cover_letter(
                    job_title=job.get("title", ""),
                    company=job.get("company", ""),
                    job_description=job.get("description", ""),
                )
            return self._last_cover_letter[:3000]

        # Gender, ethnicity, disability, veteran → leave blank (handled by _skip_voluntary)
        if any(r.search(label) for r in (_RE_GENDER, _RE_ETHNICITY, _RE_DISABILITY, _RE_VETERAN)):
            return None

        return None

    def _classify_radio(
        self, legend: str, profile: CandidateProfile
    ) -> Optional[str]:
        """Return 'Yes' or 'No' for a radio fieldset, or None to skip."""
        if _RE_WORK_AUTH.search(legend):
            # Authorized to work in the country?
            # True for work_authorized_countries, default Yes for India
            return "Yes"

        if _RE_VISA.search(legend):
            return "Yes" if profile.needs_visa_sponsorship else "No"

        if _RE_RELOCATE.search(legend):
            return "Yes" if profile.willing_to_relocate else "No"

        if _RE_REMOTE.search(legend):
            pref = (profile.work_mode_preference or "").lower()
            if "remote" in pref or "hybrid" in pref:
                return "Yes"
            return "No"

        # Skip voluntary disclosures — handled separately
        if any(r.search(legend) for r in (_RE_GENDER, _RE_ETHNICITY, _RE_DISABILITY, _RE_VETERAN)):
            return None

        return None

    def _classify_dropdown(
        self, label: str, profile: CandidateProfile
    ) -> Optional[str]:
        """Return preferred dropdown option text for known label types."""
        if _RE_HEAR.search(label):
            return "Online Job Board"

        if _RE_VISA.search(label):
            return "No" if not profile.needs_visa_sponsorship else "Yes"

        if _RE_RELOCATE.search(label):
            return "Yes" if profile.willing_to_relocate else "No"

        # Notice / availability period dropdown
        if _RE_NOTICE.search(label):
            days = profile.notice_period_days or 0
            if days == 0:
                return "Immediately"
            elif days <= 30:
                return "30 days"
            elif days <= 60:
                return "60 days"
            else:
                return "90 days"

        return None

    async def _fill_if_empty(self, page: Page, selector: str, value: str):
        """Fill a field only if it's currently empty."""
        if not value:
            return
        try:
            el = page.locator(selector).first
            if not await el.is_visible(timeout=1_500):
                return
            current = await el.input_value()
            if current.strip():
                return
            await el.click(click_count=3)
            await el.fill(value)
            await random_delay(0.3, 0.6)
        except Exception:
            pass
    
        # ── Day 17: new methods ───────────────────────────────────────────────────

    async def _select_apply_method(self, page: Page):
        """On start page, pick 'Upload Resume' then click Continue."""
        for sel in _START_UPLOAD_LABELS:
            lbl = page.locator(sel).first
            try:
                if await lbl.is_visible(timeout=1_500):
                    await lbl.click()
                    await random_delay(0.5, 1.0)
                    print("[Workday] Selected Upload Resume method")
                    break
            except Exception:
                continue

        for sel in _START_CONTINUE_BTNS:
            btn = page.locator(sel).first
            try:
                if await btn.is_visible(timeout=2_000):
                    await btn.click()
                    await random_delay(1, 2)
                    return
            except Exception:
                continue

    async def _handle_resume_parsed(self, page: Page):
        """After resume upload, Workday may show parsed entries for review. Confirm them."""
        for sel in _RESUME_CONFIRM_BTNS:
            btn = page.locator(sel).first
            try:
                if await btn.is_visible(timeout=2_000):
                    await btn.click()
                    await random_delay(1, 2)
                    print("[Workday] Confirmed parsed resume data")
                    return
            except Exception:
                continue

    async def _fill_date_segment(
        self, page: Page, parent_id: str, month: int, year: int, day: int = 1
    ):
        """
        Fill a Workday segmented date field.
        parent_id = data-automation-id of the date container, e.g. 'startDate'.
        Handles both segmented (month/day/year inputs) and single MM/DD/YYYY formats.
        """
        base = f'[data-automation-id="{parent_id}"]'
        month_inp = page.locator(f'{base} {_DATE_MONTH}').first

        if await month_inp.is_visible(timeout=1_500):
            await month_inp.click(click_count=3)
            await month_inp.fill(str(month))
            await asyncio.sleep(0.2)

            day_inp = page.locator(f'{base} {_DATE_DAY}').first
            if await day_inp.is_visible(timeout=500):
                await day_inp.click(click_count=3)
                await day_inp.fill(str(day))
                await asyncio.sleep(0.2)

            year_inp = page.locator(f'{base} {_DATE_YEAR}').first
            if await year_inp.is_visible(timeout=1_000):
                await year_inp.click(click_count=3)
                await year_inp.fill(str(year))
                await page.keyboard.press("Tab")
            return

        # Fallback: single text input
        text_inp = page.locator(
            f'{base} input[placeholder*="MM"], {base} input[type="date"]'
        ).first
        if await text_inp.is_visible(timeout=1_000):
            await text_inp.click(click_count=3)
            await text_inp.fill(f"{month:02d}/{day:02d}/{year}")
            await page.keyboard.press("Tab")

    async def _add_work_experience(self, page: Page, profile: CandidateProfile) -> bool:
        """Add current job to work history if the section is empty."""
        from datetime import datetime

        # Skip if entries already exist (resume was parsed successfully)
        existing = await page.locator(
            f'{_WX_SECTION} [data-automation-id*="edit"], {_WX_SECTION} table tr'
        ).count()
        if existing > 0:
            print("[Workday] Work history already populated — skipping manual add")
            return True

        clicked = False
        for sel in _WX_ADD_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2_000):
                await btn.click()
                clicked = True
                break
        if not clicked:
            return False

        await random_delay(1, 2)

        # Job title
        title_inp = page.locator(_WX_TITLE).first
        if await title_inp.is_visible(timeout=3_000):
            await title_inp.fill(profile.current_role or "")
            await random_delay(0.3, 0.6)

        # Company (autocomplete — Tab to dismiss)
        company_inp = page.locator(_WX_COMPANY).first
        if await company_inp.is_visible(timeout=2_000):
            await company_inp.fill(profile.current_company or "")
            await page.keyboard.press("Tab")
            await random_delay(0.3, 0.6)

        # "Currently work here" checkbox
        curr_cb = page.locator(_WX_CURRENT).first
        if await curr_cb.is_visible(timeout=2_000):
            if not await curr_cb.is_checked():
                await curr_cb.check()
            await random_delay(0.2, 0.4)

        # Start date — approximate from total_experience_years
        now = datetime.now()
        exp_years = int(profile.total_experience_years or 1)
        await self._fill_date_segment(
            page, "startDate",
            month=now.month, year=now.year - exp_years
        )
        await random_delay(0.3, 0.6)

        # Brief description from skills
        if profile.skills:
            desc = (
                f"Working as {profile.current_role} at {profile.current_company}. "
                f"Key skills: {', '.join(profile.skills[:8])}."
            )
            desc_ta = page.locator(_WX_DESC).first
            if await desc_ta.is_visible(timeout=2_000):
                await desc_ta.fill(desc[:500])
                await random_delay(0.3, 0.5)

        for sel in _WX_SAVE_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2_000):
                await btn.click()
                await random_delay(1, 2)
                break

        print("[Workday] Work experience entry added")
        return True

    async def _add_education(self, page: Page, profile: CandidateProfile) -> bool:
        """Add highest education entry if the section is empty."""
        from datetime import datetime

        existing = await page.locator(
            f'{_ED_SECTION} [data-automation-id*="edit"], {_ED_SECTION} table tr'
        ).count()
        if existing > 0:
            print("[Workday] Education already populated — skipping manual add")
            return True

        clicked = False
        for sel in _ED_ADD_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2_000):
                await btn.click()
                clicked = True
                break
        if not clicked:
            return False

        await random_delay(1, 2)

        degree_option, field_of_study, school_name = _parse_education_string(
            profile.highest_education or "Bachelor's Degree"
        )

        # School (autocomplete)
        for sel in _ED_SCHOOL:
            school_inp = page.locator(sel).first
            if await school_inp.is_visible(timeout=2_000):
                if school_name:
                    await school_inp.fill(school_name)
                    await random_delay(1, 1.5)
                    first_opt = page.locator('[role="option"]').first
                    if await first_opt.is_visible(timeout=2_000):
                        await first_opt.click()
                    else:
                        await page.keyboard.press("Tab")
                break
        await random_delay(0.3, 0.6)

        # Degree dropdown
        degree_btn = page.locator(_ED_DEGREE).first
        if await degree_btn.is_visible(timeout=2_000):
            await degree_btn.click()
            await random_delay(0.5, 1.0)
            listbox = page.locator('[role="listbox"]').first
            if await listbox.is_visible(timeout=2_000):
                opts = await listbox.locator('[role="option"]').all()
                selected = False
                for opt in opts:
                    if degree_option.lower() in (await opt.inner_text()).strip().lower():
                        await opt.click()
                        selected = True
                        break
                if not selected and opts:
                    await opts[0].click()
            await random_delay(0.3, 0.6)

        # Field of study
        for sel in _ED_FIELD:
            field_inp = page.locator(sel).first
            if await field_inp.is_visible(timeout=1_500):
                if field_of_study:
                    await field_inp.fill(field_of_study)
                    await page.keyboard.press("Tab")
                break
        await random_delay(0.3, 0.5)

        # Compute grad year from experience
        now = datetime.now()
        exp_years = int(profile.total_experience_years or 0)
        grad_year = now.year - exp_years
        study_duration = 2 if "master" in degree_option.lower() else 4
        start_year = grad_year - study_duration

        await self._fill_date_segment(page, "startDate", month=7, year=start_year)
        await self._fill_date_segment(page, "endDate",   month=6, year=grad_year)
        await random_delay(0.3, 0.5)

        for sel in _ED_SAVE_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2_000):
                await btn.click()
                await random_delay(1, 2)
                break

        print("[Workday] Education entry added")
        return True

    async def _fill_cover_letter_section(self, page: Page, job: dict):
        """Fill cover letter textarea, or upload as file if only file input is present."""
        if not self._last_cover_letter:
            from app.apply.cover_letter import generate_cover_letter
            self._last_cover_letter = generate_cover_letter(
                job_title=job.get("title", ""),
                company=job.get("company", ""),
                job_description=job.get("description", ""),
            )
        cl_text = self._last_cover_letter

        # Try textarea first
        for sel in _CL_TEXTAREAS:
            ta = page.locator(sel).first
            try:
                if await ta.is_visible(timeout=1_500):
                    current = await ta.input_value()
                    if not current.strip():
                        await ta.click()
                        await ta.fill(cl_text[:3000])
                        await random_delay(0.5, 1.0)
                        print("[Workday] Cover letter filled in textarea")
                    return
            except Exception:
                continue

        # Fallback: file upload (write CL to a .txt in temp/)
        for sel in _CL_UPLOAD_INPUTS:
            try:
                inp = page.locator(sel).first
                if await inp.is_visible(timeout=1_500):
                    cl_path = "temp/cover_letter.txt"
                    os.makedirs("temp", exist_ok=True)
                    with open(cl_path, "w", encoding="utf-8") as f:
                        f.write(cl_text)
                    await inp.set_input_files(cl_path)
                    await random_delay(1, 2)
                    print("[Workday] Cover letter uploaded as file")
                    return
            except Exception:
                continue

    async def _check_and_fix_errors(self, page: Page) -> int:
        """Scan for validation error indicators. Returns count of visible errors."""
        error_count = 0
        for sel in _ERR_SELECTORS:
            try:
                errs = await page.locator(sel).all()
                for err in errs:
                    if await err.is_visible(timeout=200):
                        error_count += 1
                        print(f"[Workday] Validation error: {(await err.inner_text()).strip()}")
            except Exception:
                continue
        return error_count
