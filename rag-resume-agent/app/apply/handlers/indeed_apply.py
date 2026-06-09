# Handles Indeed India's native apply flow (when the job uses Indeed's
# own application system, not a redirect to a company ATS).
#
# Flow:
#   1. Launch browser with persistent Indeed profile (data/indeed_profile/)
#   2. Ensure logged in — auto-login if INDEED_EMAIL + INDEED_PASSWORD set
#   3. Navigate to job's viewjob URL
#   4. Click "Apply now" — detect if it's native or external ATS
#      - External ATS → mark_skipped("external_ats") and return False
#      - Native Indeed apply → proceed
#   5. Step through the Indeed apply modal:
#      - Resume section (select existing or upload)
#      - Contact info (usually pre-filled)
#      - Screening questions (number/radio/select/text)
#      - Review + Submit
#   6. Confirm "Application submitted" banner
#
# All personal data comes from candidate_profile.py (RAG knowledge base).

import asyncio
import os
import random
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile
from app.apply.account_store import get_email, get_password
from app.linkedin.browser import random_delay

# ── Profile paths ──────────────────────────────────────────────────────────────
_PROFILE_DIR = "data/indeed_profile"
_LOGIN_URL   = "https://in.indeed.com/account/login"
_HOME_URL    = "https://in.indeed.com/"

# ── Selectors ─────────────────────────────────────────────────────────────────

# Login
_EMAIL_INPUT       = 'input[type="email"], input[name="email"], #ifl-InputFormField-3'
_CONTINUE_BTN_LOGIN = 'button:has-text("Continue"), button[type="submit"]'
_SIGNIN_CODE_BTN   = 'button:has-text("Sign in with code"), a:has-text("Sign in with code")'
_OTP_INPUT         = 'input[name="otp"], input[type="tel"], input[maxlength="6"], input[placeholder*="code" i]'
_SIGNIN_BTN        = 'button:has-text("Sign in"), button[type="submit"]'
_PASSKEY_SKIP      = 'button:has-text("Not now"), button:has-text("Skip"), button:has-text("Maybe later")'
_LOGGED_IN         = '.gnav-LoggedInAccount, [data-testid="gnav-account-menu"]'

# Already applied
_ALREADY_APPLIED = [
    'span:has-text("Applied")',
    '[data-testid="applied-badge"]',
    'div:has-text("You applied")',
]

# Apply button on viewjob page
_APPLY_BTN = [
    'button[data-jk]',
    'button.ia-IndeedApplyButton',
    'button:has-text("Apply now")',
    'a.ia-IndeedApplyButton',
    '[data-testid="applyButton"]',
]

# Signal that this is an external ATS (apply leaves Indeed)
_EXTERNAL_SIGNALS = [
    'a:has-text("Apply on company site")',
    'button:has-text("Apply on company site")',
    '[data-testid="companysite-apply"]',
]

# Indeed native apply container
_IA_CONTAINER = '#ia-container, .ia-applicant, [data-testid="ia-Header"]'

# Steps inside the apply modal
_CONTINUE_BTN = [
    'button[data-testid="ia-continueButton"]',
    'button[data-automation="ia-continueButton"]',
    'button:has-text("Continue")',
    'button:has-text("Next")',
]
_SUBMIT_BTN = [
    'button[data-testid="ia-continueButton"]:has-text("Submit")',
    'button[data-automation="ia-continueButton"]:has-text("Submit")',
    'button:has-text("Submit your application")',
    'button:has-text("Submit")',
]

# Resume section
_RESUME_CARD        = '.ia-Upload-title, .ia-Resume-card'
_RESUME_RADIO       = '.ia-Resume-card input[type="radio"]'
_RESUME_UPLOAD_BTN  = 'label:has-text("Upload"), button:has-text("Upload")'
_RESUME_FILE_INPUT  = 'input[type="file"]'

# Question fields
_QUESTION_CONTAINER = '.ia-Questions-item, [data-testid="ia-questionList"] > div'
_QUESTION_LABEL     = 'label, legend, .ia-Questions-label'

# Success
_SUCCESS = [
    'h1:has-text("Your application was sent")',
    'div:has-text("Application submitted")',
    '[data-testid="ia-SuccessPage"]',
    '.ia-Success',
]


class IndeedApplyHandler(BaseHandler):
    ats_type = "indeed"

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
                locale="en-IN",
            )
            page = await context.new_page()
            try:
                logged_in = await self._ensure_logged_in(page)
                if not logged_in:
                    print("[Indeed] Could not log in — skipping")
                    return False
                return await self._apply_flow(page, job)
            finally:
                await page.close()

    # ── Login ─────────────────────────────────────────────────────────────────

    async def _ensure_logged_in(self, page: Page) -> bool:
        await page.goto(_HOME_URL, wait_until="domcontentloaded")
        await random_delay(2, 3)

        if await page.locator(_LOGGED_IN).is_visible(timeout=4000):
            print("[Indeed] Session active")
            return True

        email = get_email("indeed") or ""
        if not email:
            print("[Indeed] No credentials — add via dashboard → Accounts")
            return False

        print("[Indeed] Logging in via OTP flow...")
        await page.goto(_LOGIN_URL, wait_until="domcontentloaded")
        await random_delay(1, 2)

        # Step 1: enter email and click Continue
        await self._fill_field(page, _EMAIL_INPUT, email)
        await random_delay(0.5, 1.0)
        btn = page.locator(_CONTINUE_BTN_LOGIN).first
        if await btn.is_visible(timeout=3000):
            await btn.click()
        await random_delay(1.5, 2.5)

        # Step 2: choose "Sign in with code" (OTP) over Google
        code_btn = page.locator(_SIGNIN_CODE_BTN).first
        if await code_btn.is_visible(timeout=5000):
            await code_btn.click()
            await random_delay(1.5, 2.5)
        else:
            print("[Indeed] 'Sign in with code' button not found — page may have changed")

        # Step 3: wait for OTP field then ask user to enter OTP in terminal
        otp_field = page.locator(_OTP_INPUT).first
        try:
            await otp_field.wait_for(state="visible", timeout=15000)
        except Exception:
            print("[Indeed] OTP input not found — browser is open for manual login")
            input("[Indeed] Complete login manually then press Enter to continue...")
            return await page.locator(_LOGGED_IN).is_visible(timeout=5000)

        print("\n[Indeed] OTP sent to your email. Check your inbox.")
        otp = input("[Indeed] Enter the OTP code: ").strip()
        await otp_field.fill(otp)
        await random_delay(0.5, 1.0)

        # Step 4: click Sign in
        sign_in = page.locator(_SIGNIN_BTN).first
        if await sign_in.is_visible(timeout=3000):
            await sign_in.click()
        await random_delay(2, 3)

        # Step 5: dismiss passkey prompt if it appears
        passkey_skip = page.locator(_PASSKEY_SKIP).first
        if await passkey_skip.is_visible(timeout=5000):
            await passkey_skip.click()
            await random_delay(1, 2)

        if await page.locator(_LOGGED_IN).is_visible(timeout=5000):
            print("[Indeed] Logged in — session saved to profile")
            return True

        print("[Indeed] Login may have failed — check browser window")
        return False

    # ── Apply flow ────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()

        await page.goto(job.get("apply_url") or job["link"], wait_until="domcontentloaded")
        await random_delay(2, 4)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Indeed] Already applied: {job.get('title')}")
                return True

        # Check for external apply (company site) — skip these
        for sel in _EXTERNAL_SIGNALS:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Indeed] External ATS job — skipping native apply handler")
                from app.apply.queue import mark_skipped
                mark_skipped(job["link"], "indeed_external_ats")
                return False

        # Click Apply
        clicked     = False
        new_page_ref = None

        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                # Listen for possible new tab opening
                async with page.context.expect_page() as page_info:
                    await btn.click()
                    try:
                        new_page_ref = await asyncio.wait_for(
                            page_info.value, timeout=3
                        )
                    except asyncio.TimeoutError:
                        pass   # stayed on same page = native apply
                clicked = True
                break

        if not clicked:
            print(f"[Indeed] No Apply button: {job.get('link')}")
            return False

        # If a new tab opened → external ATS
        if new_page_ref:
            print("[Indeed] Apply opened new tab (external ATS) — skipping")
            await new_page_ref.close()
            from app.apply.queue import mark_skipped
            mark_skipped(job["link"], "indeed_external_ats_new_tab")
            return False

        await random_delay(2, 3)

        # Wait for the Indeed native apply container
        try:
            await page.locator(_IA_CONTAINER).wait_for(state="visible", timeout=10000)
        except Exception:
            print("[Indeed] Native apply container did not appear")
            return False

        print("[Indeed] Native apply opened — stepping through form")

        cover_letter = self._generate_cover_letter(job)
        self._last_cover_letter = cover_letter

        # Step through the apply wizard
        return await self._step_through_apply(page, job, profile, cover_letter)

    # ── Wizard stepper ────────────────────────────────────────────────────────

    async def _step_through_apply(
        self, page: Page, job: dict, profile, cover_letter: str
    ) -> bool:

        for step_num in range(10):
            await random_delay(1.0, 2.0)
            print(f"[Indeed] Apply step {step_num + 1}")

            # Fill everything visible on this step
            await self._fill_step(page, job, profile, cover_letter)

            # Check for success (submitted)
            for sel in _SUCCESS:
                if await page.locator(sel).is_visible(timeout=2000):
                    print(f"[Indeed] Submitted: {job.get('title')}")
                    return True

            # Submit (final step)
            for sel in _SUBMIT_BTN:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await random_delay(1.0, 2.0)
                    await btn.click()
                    await random_delay(2, 4)
                    # Check success
                    for s_sel in _SUCCESS:
                        if await page.locator(s_sel).is_visible(timeout=5000):
                            print(f"[Indeed] Submitted: {job.get('title')}")
                            return True
                    break

            # Continue to next step
            moved = False
            for sel in _CONTINUE_BTN:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    moved = True
                    break

            if not moved:
                print(f"[Indeed] Stuck on step {step_num + 1}")
                break

        return False

    # ── Step filler ───────────────────────────────────────────────────────────

    async def _fill_step(self, page: Page, job: dict, profile, cover_letter: str):
        """Fills all visible form elements on the current step."""

        # Resume section
        await self._handle_resume(page)

        # All question items on this step
        question_items = await page.locator(
            '.ia-Questions-item, '
            '[data-testid="ia-questionList"] > div, '
            '.ia-BasePage-body fieldset, '
            '.ia-BasePage-body .ia-Form-field'
        ).all()

        for item in question_items:
            await self._fill_question(page, item, profile, job, cover_letter)

    async def _fill_question(self, page: Page, item, profile, job: dict, cover_letter: str):
        """Reads the question label and fills the appropriate input."""

        # Get label text
        label_text = ""
        for sel in (_QUESTION_LABEL,):
            lbl = item.locator(sel).first
            if await lbl.is_visible(timeout=300):
                label_text = (await lbl.inner_text()).strip()
                break

        lower = label_text.lower()

        # ── select dropdown ───────────────────────────────────────────────────
        select_el = item.locator("select").first
        if await select_el.is_visible(timeout=300):
            answer = self._profile_answer(lower, profile)
            if answer:
                try:
                    await select_el.select_option(label=answer)
                except Exception:
                    try:
                        await select_el.select_option(value=answer)
                    except Exception:
                        pass
            return

        # ── radio group ───────────────────────────────────────────────────────
        radios = await item.locator('input[type="radio"]').all()
        if radios:
            answer = self._profile_answer(lower, profile)
            if answer:
                target_lbl = item.locator(f'label:has-text("{answer}")').first
                if await target_lbl.is_visible(timeout=300):
                    await target_lbl.click()
                    await asyncio.sleep(0.2)
            return

        # ── number input ──────────────────────────────────────────────────────
        num_inp = item.locator('input[type="number"]').first
        if await num_inp.is_visible(timeout=300):
            answer = self._profile_answer(lower, profile)
            if answer:
                await num_inp.click(click_count=3)
                await num_inp.fill(str(answer))
            return

        # ── textarea (cover letter or extra info) ─────────────────────────────
        textarea = item.locator("textarea").first
        if await textarea.is_visible(timeout=300):
            if "cover" in lower and cover_letter:
                await textarea.fill(cover_letter[:3000])
            elif "additional" in lower or "describe" in lower:
                # Brief summary from profile
                summary = f"{profile.total_experience_years} years of experience in {', '.join(profile.skills[:5])}."
                await textarea.fill(summary)
            return

        # ── text input ────────────────────────────────────────────────────────
        text_inp = item.locator('input[type="text"], input:not([type])').first
        if await text_inp.is_visible(timeout=300):
            current = await text_inp.input_value()
            if not current.strip():
                answer = self._profile_answer(lower, profile)
                if answer:
                    await text_inp.fill(str(answer))
            return

    def _profile_answer(self, label_lower: str, profile) -> Optional[str]:
        """
        Maps a question label to the candidate's RAG profile answer.
        Returns None to leave the field untouched.
        """
        if "experience" in label_lower and "year" in label_lower:
            return str(int(profile.total_experience_years))
        if "notice" in label_lower:
            return str(profile.notice_period_days)
        if "current" in label_lower and "ctc" in label_lower:
            return str(profile.current_ctc_lpa)
        if "expected" in label_lower and ("ctc" in label_lower or "salary" in label_lower):
            return str(profile.expected_ctc_lpa)
        if "phone" in label_lower or "mobile" in label_lower:
            return profile.phone
        if "city" in label_lower or "location" in label_lower:
            return profile.city
        if "relocat" in label_lower:
            return "Yes" if profile.willing_to_relocate else "No"
        if "authorized" in label_lower or "work permit" in label_lower:
            return "Yes"
        if "sponsor" in label_lower and "visa" in label_lower:
            return "Yes" if profile.needs_visa_sponsorship else "No"
        if "remote" in label_lower:
            return "Yes"
        if "education" in label_lower or "degree" in label_lower:
            return profile.highest_education
        return None

    # ── Resume section ────────────────────────────────────────────────────────

    async def _handle_resume(self, page: Page):
        """
        Select existing Indeed resume if available, otherwise upload from temp/.
        Indeed stores resumes on their server — first radio = most recent.
        """
        # Existing resumes on Indeed
        radios = await page.locator(_RESUME_RADIO).all()
        if radios:
            first = radios[0]
            if not await first.is_checked():
                await first.click()
                await asyncio.sleep(0.5)
                print("[Indeed] Selected existing resume")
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
            print(f"[Indeed] Uploaded resume: {resume_path}")
        except Exception as e:
            print(f"[Indeed] Resume upload failed: {e}")
