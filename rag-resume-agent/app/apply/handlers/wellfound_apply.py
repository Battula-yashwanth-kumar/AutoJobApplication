# Handles Wellfound (AngelList Talent) native apply flow.
# Reuses data/wellfound_profile/ — same persistent session as the scraper,
# so no second login is needed.
#
# Flow:
#   1. Launch browser with data/wellfound_profile/ (session already active)
#   2. Navigate to job URL
#   3. Detect apply type:
#      a. Wellfound native modal → fill intro, resume, questions → submit
#      b. External ATS redirect → mark_skipped("wellfound_external_ats")
#   4. Handle the Wellfound application modal:
#      - Introduction / cover note (required on most jobs)
#      - Resume (select existing or upload)
#      - Custom employer questions (text / radio / select)
#   5. Submit → confirm "Application sent" banner
#
# All personal data from candidate_profile.py (RAG).

import asyncio
import os
import random
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.smart_apply_mixin import SmartApplyMixin
from app.apply.candidate_profile import get_candidate_profile
from app.apply.account_store import get_email, get_password
from app.linkedin.browser import random_delay

# ── Profile dir (shared with WellfoundScraper) ────────────────────────────────
_PROFILE_DIR = "data/wellfound_profile"
_HOME_URL    = "https://wellfound.com/jobs"
_LOGIN_URL   = "https://wellfound.com/login"

# ── Selectors ─────────────────────────────────────────────────────────────────

# Already applied
_ALREADY_APPLIED = [
    '[data-test="applied-badge"]',
    'span:has-text("Applied")',
    'div:has-text("You applied")',
    'button:has-text("Applied")',
]

# Apply button on job detail page
_APPLY_BTN = [
    'button:has-text("Apply")',
    '[data-test="apply-button"]',
    'a[href*="apply"]',
    'button.apply-btn',
    '[class*="ApplyButton"]',
]

# External signals — apply goes to company site
_EXTERNAL_SIGNALS = [
    'a:has-text("Apply on company site")',
    'button:has-text("Apply on company website")',
    '[data-test="external-apply"]',
]

# Application modal container
_MODAL = [
    '[class*="ApplyModal"]',
    '[class*="apply-modal"]',
    '[data-test="apply-modal"]',
    '.modal-content',
    '[class*="ApplicationForm"]',
]

# Introduction / cover note (required on Wellfound)
_INTRO_FIELD = [
    'textarea[name="message"]',
    'textarea[name="introduction"]',
    'textarea[placeholder*="Why"]',
    'textarea[placeholder*="introduction"]',
    'textarea[placeholder*="yourself"]',
    'textarea[placeholder*="interest"]',
    '[data-test="application-message"] textarea',
    '[class*="Introduction"] textarea',
]

# Resume section
_RESUME_CARD       = '[class*="ResumeCard"], [data-test="resume-option"]'
_RESUME_RADIO      = '[class*="ResumeCard"] input[type="radio"], [data-test="resume-option"] input'
_RESUME_UPLOAD_BTN = 'button:has-text("Upload resume"), label:has-text("Upload")'
_RESUME_FILE_INPUT = 'input[type="file"]'

# Custom questions
_QUESTION_BLOCK = [
    '[class*="Question"]',
    '[data-test*="question"]',
    '.application-question',
    '[class*="FormField"]',
]
_QUESTION_LABEL = 'label, legend, [class*="Label"], [class*="question-text"]'

# Submit
_SUBMIT_BTN = [
    'button[type="submit"]:has-text("Submit")',
    'button:has-text("Submit application")',
    'button:has-text("Apply")',
    '[data-test="submit-application"]',
]

# Success
_SUCCESS = [
    'div:has-text("Application sent")',
    'div:has-text("Application submitted")',
    '[data-test="application-success"]',
    '[class*="SuccessMessage"]',
    'h2:has-text("Applied")',
]


class WellfoundApplyHandler(SmartApplyMixin, BaseHandler):
    ats_type = "wellfound"

    async def apply(self, job: dict) -> bool:
        os.makedirs(_PROFILE_DIR, exist_ok=True)

        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=_PROFILE_DIR,
                headless=False,
                args=["--start-maximized"],
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 800},
            )
            page = await context.new_page()
            try:
                if not await self._ensure_logged_in(page):
                    print("[Wellfound] Could not log in — skipping")
                    return False
                return await self._apply_flow(page, job)
            finally:
                await page.close()

    # ── Login (LLM-guided) ────────────────────────────────────────────────────

    async def _ensure_logged_in(self, page: Page) -> bool:
        email    = get_email("wellfound")    or ""
        password = get_password("wellfound") or ""

        if not email or not password:
            print("[Wellfound] No credentials — add via dashboard → Accounts")
            return False

        return await self._smart_login(
            page,
            platform="Wellfound",
            home_url=_HOME_URL,
            login_url=_LOGIN_URL,
            email=email,
            password=password,
        )

    # ── Apply flow ────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()

        await page.goto(job["link"], wait_until="domcontentloaded")

        # Wellfound is React — wait for content to hydrate
        await random_delay(3, 5)
        await page.keyboard.press("End")   # trigger lazy load
        await random_delay(1, 2)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Wellfound] Already applied: {job.get('title')}")
                return True

        # Check for external apply link
        for sel in _EXTERNAL_SIGNALS:
            if await page.locator(sel).is_visible(timeout=2000):
                print("[Wellfound] External ATS job — skipping")
                from app.apply.queue import mark_skipped
                mark_skipped(job["link"], "wellfound_external_ats")
                return False

        # Click Apply — watch for new tab (external ATS) vs same-page modal
        clicked     = False
        new_tab_ref = None

        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=4000):
                async with page.context.expect_page() as tab_info:
                    await btn.click()
                    try:
                        new_tab_ref = await asyncio.wait_for(tab_info.value, timeout=3)
                    except asyncio.TimeoutError:
                        pass    # stayed on same page — native modal
                clicked = True
                break

        if not clicked:
            print(f"[Wellfound] No Apply button: {job.get('link')}")
            return False

        if new_tab_ref:
            print("[Wellfound] Apply opened external tab — skipping")
            await new_tab_ref.close()
            from app.apply.queue import mark_skipped
            mark_skipped(job["link"], "wellfound_external_ats_new_tab")
            return False

        await random_delay(2, 3)

        # Wait for modal
        modal_visible = False
        for sel in _MODAL:
            if await page.locator(sel).is_visible(timeout=8000):
                modal_visible = True
                break

        if not modal_visible:
            # Some Wellfound jobs render the form inline — continue anyway
            print("[Wellfound] Modal not found — trying inline form")

        cover_letter = self._generate_cover_letter(job)
        self._last_cover_letter = cover_letter

        return await self._fill_application(page, job, profile, cover_letter)

    # ── Application filler ────────────────────────────────────────────────────

    async def _fill_application(
        self, page: Page, job: dict, profile, cover_letter: str
    ) -> bool:
        """Fills intro, resume, and all custom questions, then submits."""

        # ── Introduction / cover note ─────────────────────────────────────────
        for sel in _INTRO_FIELD:
            textarea = page.locator(sel).first
            if await textarea.is_visible(timeout=3000):
                intro = self._build_intro(job, profile, cover_letter)
                await textarea.click()
                await asyncio.sleep(0.3)
                await page.keyboard.press("Control+a")
                await page.keyboard.type(intro[:2000], delay=random.randint(15, 40))
                await random_delay(0.5, 1.0)
                break

        # ── Resume section ────────────────────────────────────────────────────
        await self._handle_resume(page)

        # ── Custom employer questions ─────────────────────────────────────────
        await self._fill_custom_questions(page, profile)

        # ── Submit ────────────────────────────────────────────────────────────
        await random_delay(1.5, 2.5)

        submitted = False
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                submitted = True
                break

        if not submitted:
            print("[Wellfound] Submit button not found")
            return False

        await random_delay(2, 5)

        # Confirm success
        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=8000):
                print(f"[Wellfound] Submitted: {job.get('title')}")
                return True

        # Fallback: modal closed = success
        all_modals_closed = True
        for sel in _MODAL:
            if await page.locator(sel).is_visible(timeout=2000):
                all_modals_closed = False
                break

        if all_modals_closed:
            print(f"[Wellfound] Submitted (modal closed): {job.get('title')}")
            return True

        print("[Wellfound] Submission unclear")
        return False

    # ── Resume handling ───────────────────────────────────────────────────────

    async def _handle_resume(self, page: Page):
        """
        Selects existing Wellfound resume (first radio) or uploads from temp/.
        Wellfound stores previously uploaded resumes per user account.
        """
        # Existing resume cards
        radios = await page.locator(_RESUME_RADIO).all()
        if radios:
            first = radios[0]
            if not await first.is_checked():
                await first.click()
                await asyncio.sleep(0.5)
                print("[Wellfound] Selected existing resume")
            return

        # Upload from disk
        resume_path = self._get_resume_path()
        if not resume_path:
            return

        upload_btn = page.locator(_RESUME_UPLOAD_BTN).first
        if await upload_btn.is_visible(timeout=2000):
            await upload_btn.click()
            await asyncio.sleep(1.5)

        try:
            file_input = page.locator(_RESUME_FILE_INPUT).first
            await file_input.set_input_files(resume_path, timeout=5000)
            await asyncio.sleep(2.0)
            print(f"[Wellfound] Uploaded resume: {resume_path}")
        except Exception as e:
            print(f"[Wellfound] Resume upload failed: {e}")

    # ── Custom questions ──────────────────────────────────────────────────────

    async def _fill_custom_questions(self, page: Page, profile):
        """Handles custom employer questions in the Wellfound application form."""
        question_blocks = []
        for sel in _QUESTION_BLOCK:
            blocks = await page.locator(sel).all()
            if blocks:
                question_blocks = blocks
                break

        for block in question_blocks:
            try:
                # Get label text
                label_text = ""
                for sel in (_QUESTION_LABEL,):
                    lbl = block.locator(sel).first
                    if await lbl.is_visible(timeout=300):
                        label_text = (await lbl.inner_text()).strip().lower()
                        break

                # Select
                select_el = block.locator("select").first
                if await select_el.is_visible(timeout=300):
                    answer = self._profile_answer(label_text, profile)
                    if answer:
                        try:
                            await select_el.select_option(label=answer)
                        except Exception:
                            await select_el.select_option(index=1)
                    continue

                # Radio
                radios = await block.locator('input[type="radio"]').all()
                if radios:
                    answer = self._profile_answer(label_text, profile)
                    if answer:
                        lbl = block.locator(f'label:has-text("{answer}")').first
                        if await lbl.is_visible(timeout=300):
                            await lbl.click()
                            await asyncio.sleep(0.2)
                    continue

                # Textarea
                textarea = block.locator("textarea").first
                if await textarea.is_visible(timeout=300):
                    existing = await textarea.input_value()
                    if not existing.strip():
                        answer = self._profile_answer(label_text, profile)
                        if answer:
                            await textarea.fill(str(answer))
                        else:
                            summary = (
                                f"{int(profile.total_experience_years)} years of experience "
                                f"in {', '.join(profile.skills[:5])}. "
                                f"Passionate about building impactful products."
                            )
                            await textarea.fill(summary[:500])
                    continue

                # Text / Number
                inp = block.locator('input[type="text"], input[type="number"]').first
                if await inp.is_visible(timeout=300):
                    existing = await inp.input_value()
                    if not existing.strip():
                        answer = self._profile_answer(label_text, profile)
                        if answer:
                            await inp.fill(str(answer))
                    continue

            except Exception as e:
                print(f"[Wellfound] Question fill error: {e}")
                continue

    def _profile_answer(self, label_lower: str, profile) -> Optional[str]:
        """Maps question label to RAG profile value."""
        if "experience" in label_lower and "year" in label_lower:
            return str(int(profile.total_experience_years))
        if "notice" in label_lower:
            return str(profile.notice_period_days)
        if "current" in label_lower and ("ctc" in label_lower or "salary" in label_lower):
            return str(profile.current_ctc_lpa)
        if "expected" in label_lower and ("ctc" in label_lower or "salary" in label_lower):
            return str(profile.expected_ctc_lpa)
        if "phone" in label_lower or "mobile" in label_lower:
            return profile.phone
        if "city" in label_lower or "location" in label_lower:
            return profile.city
        if "relocat" in label_lower:
            return "Yes" if profile.willing_to_relocate else "No"
        if "remote" in label_lower:
            return "Yes"
        if "authorized" in label_lower:
            return "Yes"
        if "sponsor" in label_lower:
            return "Yes" if profile.needs_visa_sponsorship else "No"
        if "education" in label_lower or "degree" in label_lower:
            return profile.highest_education
        if "skill" in label_lower:
            return ", ".join(profile.skills[:8])
        return None

    # ── Introduction builder ──────────────────────────────────────────────────

    def _build_intro(self, job: dict, profile, cover_letter: str) -> str:
        """
        Wellfound intro field is 300-500 chars max — not a full cover letter.
        Uses first paragraph of cover letter or builds a short intro from profile.
        """
        if cover_letter:
            # Take first 400 chars (first paragraph usually) of the generated CL
            paragraphs = [p.strip() for p in cover_letter.split("\n") if p.strip()]
            if paragraphs:
                return paragraphs[0][:400]

        # Fallback: build from profile
        skills_str = ", ".join(profile.skills[:5])
        return (
            f"Hi! I'm {profile.name or 'a developer'} with "
            f"{int(profile.total_experience_years)} years of experience in {skills_str}. "
            f"I'm excited about the {job.get('title', 'role')} opportunity at "
            f"{job.get('company', 'your company')} and would love to contribute."
        )[:400]
