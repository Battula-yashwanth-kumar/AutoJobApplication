# Handles Internshala's Quick Apply flow (jobs + internships).
#
# Flow:
#   1. Launch browser with persistent Internshala profile (data/internshala_profile/)
#   2. Ensure logged in — auto-login if INTERNSHALA_EMAIL + INTERNSHALA_PASSWORD set
#   3. Navigate to job detail page
#   4. Dismiss login popup (Internshala always shows it for unrecognised sessions)
#   5. Click Apply → detect Quick Apply modal vs External ATS redirect
#   6. Fill Quick Apply form:
#      - Cover letter (required)
#      - Availability / start date (internships)
#      - Expected CTC (jobs)
#      - Custom employer questions (text / radio / checkbox)
#   7. Submit → confirm success banner
#
# All personal data from candidate_profile.py (RAG).

import asyncio
import os
import random
from datetime import datetime, timedelta
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile
from app.linkedin.browser import random_delay, human_type

# ── Paths ──────────────────────────────────────────────────────────────────────
_PROFILE_DIR = "data/internshala_profile"
_HOME_URL    = "https://internshala.com"
_LOGIN_URL   = "https://internshala.com/login/user"

# ── Selectors ─────────────────────────────────────────────────────────────────

# Session check
_LOGGED_IN = [
    '#navbar-user-name',
    '.navbar-logged-in',
    '.student-name',
    'a[href="/student/dashboard"]',
]

# Login form
_EMAIL_INPUT = 'input[name="email"], input[type="email"], #email'
_PASS_INPUT  = 'input[name="password"], input[type="password"], #password'
_LOGIN_BTN   = 'button[type="submit"]:has-text("Login"), #login_submit, .btn-primary:has-text("Login")'

# Popup dismiss (Internshala aggressively shows login/register popups)
_POPUP_CLOSE = [
    '#close_popup',
    '.close-button',
    'button[aria-label="Close"]',
    '.modal-close',
    'a.close',
    '[data-dismiss="modal"]',
    'button:has-text("✕")',
    '.ic-close',
]

# Already applied
_ALREADY_APPLIED = [
    '.already_applied',
    'div:has-text("You have already applied")',
    'button:has-text("Already Applied")',
    '.applied-badge',
]

# Apply button on job detail page
_APPLY_BTN = [
    '#apply-button',
    'a.btn:has-text("Apply now")',
    'a.apply-btn',
    'button.apply-btn',
    '.btn-primary:has-text("Apply")',
    '.apply_now_btn',
    'a[id*="apply"]',
]

# Quick Apply modal / inline form
_APPLY_FORM = [
    '#apply-form',
    '.apply-form-container',
    '.internship-application-form',
    '#application-form',
    '.application_form',
]

# External apply signals
_EXTERNAL_SIGNALS = [
    'a:has-text("Apply on company website")',
    '.application-link[href*="http"]',
    'a.external-apply',
]

# Cover letter
_COVER_LETTER = [
    'textarea[name="cover_letter"]',
    '#cover_letter',
    'textarea.cover-letter-text',
    'textarea[placeholder*="cover"]',
    'textarea[placeholder*="Why"]',
    'textarea[placeholder*="yourself"]',
]

# Availability (internships ask "when can you start")
_AVAILABILITY = [
    'input[name="availability"]',
    '#availability',
    'input[placeholder*="availability"]',
    'input[placeholder*="date"]',
]

# Expected CTC (jobs)
_EXPECTED_CTC = [
    'input[name="expected_ctc"]',
    '#expected_ctc',
    'input[placeholder*="expected"]',
    'input[placeholder*="CTC"]',
]

# Custom employer questions container
_QUESTION_SECTION = [
    '.internship-application-questions .form-group',
    '.additional-questions .form-group',
    '.employer-question',
    '.custom-question',
]

# Submit
_SUBMIT_BTN = [
    'button[type="submit"]:has-text("Submit")',
    '#submit',
    'button.submit-btn',
    '.apply-btn:has-text("Submit")',
    'input[type="submit"]',
]

# Success
_SUCCESS = [
    'div:has-text("Application submitted")',
    'div:has-text("applied successfully")',
    '.success-message',
    '#application-success',
    'div:has-text("Thank you for applying")',
]


class IntershalApplyHandler(BaseHandler):
    ats_type = "internshala"

    async def apply(self, job: dict) -> bool:
        os.makedirs(_PROFILE_DIR, exist_ok=True)

        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=_PROFILE_DIR,
                headless=False,
                args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()
            try:
                if not await self._ensure_logged_in(page):
                    print("[Internshala] Could not log in — skipping")
                    return False
                return await self._apply_flow(page, job)
            finally:
                await page.close()

    # ── Login ─────────────────────────────────────────────────────────────────

    async def _ensure_logged_in(self, page: Page) -> bool:
        await page.goto(_HOME_URL, wait_until="domcontentloaded")
        await random_delay(2, 3)
        await self._dismiss_popups(page)

        for sel in _LOGGED_IN:
            if await page.locator(sel).is_visible(timeout=3000):
                print("[Internshala] Session active")
                return True

        email    = os.getenv("INTERNSHALA_EMAIL", "")
        password = os.getenv("INTERNSHALA_PASSWORD", "")

        if not email or not password:
            print("[Internshala] No credentials — manual login required in data/internshala_profile/")
            return False

        print("[Internshala] Logging in...")
        await page.goto(_LOGIN_URL, wait_until="domcontentloaded")
        await random_delay(1, 2)
        await self._dismiss_popups(page)

        await human_type(page, _EMAIL_INPUT, email)
        await random_delay(0.5, 1.0)
        await human_type(page, _PASS_INPUT, password)
        await random_delay(0.5, 1.0)

        for sel in _LOGIN_BTN.split(", "):
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                break

        await page.wait_for_load_state("networkidle")
        await random_delay(2, 3)

        for sel in _LOGGED_IN:
            if await page.locator(sel).is_visible(timeout=4000):
                print("[Internshala] Logged in")
                return True

        print("[Internshala] Login failed")
        return False

    async def _dismiss_popups(self, page: Page):
        """Internshala shows aggressive login/register popups — dismiss all of them."""
        for sel in _POPUP_CLOSE:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=1000):
                    await btn.click()
                    await asyncio.sleep(0.5)
            except Exception:
                pass

    # ── Apply flow ────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()

        await page.goto(job["link"], wait_until="domcontentloaded")
        await random_delay(2, 4)
        await self._dismiss_popups(page)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Internshala] Already applied: {job.get('title')}")
                return True

        # Check for external apply link first
        for sel in _EXTERNAL_SIGNALS:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Internshala] External ATS job — skipping")
                from app.apply.queue import mark_skipped
                mark_skipped(job["link"], "internshala_external_ats")
                return False

        # Click Apply
        clicked = False
        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                clicked = True
                break

        if not clicked:
            print(f"[Internshala] No Apply button: {job.get('link')}")
            return False

        await random_delay(2, 3)
        await self._dismiss_popups(page)

        # Wait for apply form to appear
        form_visible = False
        for sel in _APPLY_FORM:
            if await page.locator(sel).is_visible(timeout=5000):
                form_visible = True
                break

        if not form_visible:
            # May have been redirected to login despite being logged in
            # — or form rendered inline on the page
            print("[Internshala] Apply form not found — checking inline")
            if "login" in page.url:
                print("[Internshala] Redirected to login — session lost")
                return False

        return await self._fill_apply_form(page, job, profile)

    # ── Form filler ───────────────────────────────────────────────────────────

    async def _fill_apply_form(self, page: Page, job: dict, profile) -> bool:
        """Fills all sections of the Internshala Quick Apply form."""

        # ── Cover Letter ──────────────────────────────────────────────────────
        for sel in _COVER_LETTER:
            textarea = page.locator(sel).first
            if await textarea.is_visible(timeout=2000):
                cover = self._generate_cover_letter(job)
                self._last_cover_letter = cover
                if cover:
                    await textarea.click()
                    await asyncio.sleep(0.3)
                    await textarea.fill(cover[:3000])
                    await random_delay(0.5, 1.0)
                break

        # ── Availability (internships only) ───────────────────────────────────
        for sel in _AVAILABILITY:
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                # Internshala expects DD/MM/YYYY or "Immediately"
                if profile.notice_period_days == 0:
                    start_date = "Immediately"
                else:
                    date = datetime.now() + timedelta(days=profile.notice_period_days)
                    start_date = date.strftime("%d/%m/%Y")
                await inp.fill(start_date)
                await random_delay(0.3, 0.6)
                break

        # ── Expected CTC / Stipend (jobs only) ────────────────────────────────
        for sel in _EXPECTED_CTC:
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                if profile.expected_ctc_lpa:
                    await inp.click(click_count=3)
                    await inp.fill(str(profile.expected_ctc_lpa))
                    await random_delay(0.3, 0.6)
                break

        # ── Custom employer questions ─────────────────────────────────────────
        await self._fill_custom_questions(page, profile)

        # ── Submit ────────────────────────────────────────────────────────────
        await random_delay(1.0, 2.0)
        submitted = False
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                submitted = True
                break

        if not submitted:
            print("[Internshala] Submit button not found")
            return False

        await random_delay(2, 4)

        # Confirm success
        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=6000):
                print(f"[Internshala] Submitted: {job.get('title')}")
                return True

        # Fallback: URL changed (e.g. to /thankyou or /dashboard)
        if "thank" in page.url or "success" in page.url or "dashboard" in page.url:
            print(f"[Internshala] Submitted (URL changed): {job.get('title')}")
            return True

        print("[Internshala] Submission unclear")
        return False

    async def _fill_custom_questions(self, page: Page, profile):
        """
        Handles the custom employer questions section.
        Covers: text inputs, textareas, radio buttons, checkboxes, selects.
        Falls back gracefully for unknown question types.
        """
        question_groups = []
        for sel in _QUESTION_SECTION:
            groups = await page.locator(sel).all()
            if groups:
                question_groups = groups
                break

        for group in question_groups:
            try:
                # Get the question label text
                label_el  = group.locator('label, .question-text, p').first
                label_text = ""
                if await label_el.is_visible(timeout=300):
                    label_text = (await label_el.inner_text()).strip().lower()

                # ── Select dropdown ───────────────────────────────────────────
                select_el = group.locator("select").first
                if await select_el.is_visible(timeout=300):
                    answer = self._quick_answer(label_text, profile)
                    if answer:
                        try:
                            await select_el.select_option(label=answer)
                        except Exception:
                            await select_el.select_option(index=1)
                    continue

                # ── Radio buttons ─────────────────────────────────────────────
                radios = await group.locator('input[type="radio"]').all()
                if radios:
                    answer = self._quick_answer(label_text, profile)
                    if answer:
                        lbl = group.locator(f'label:has-text("{answer}")').first
                        if await lbl.is_visible(timeout=300):
                            await lbl.click()
                            await asyncio.sleep(0.2)
                    else:
                        # Default: click "Yes" for unknown radios
                        yes_lbl = group.locator('label:has-text("Yes")').first
                        if await yes_lbl.is_visible(timeout=300):
                            await yes_lbl.click()
                    continue

                # ── Checkbox ──────────────────────────────────────────────────
                checkboxes = await group.locator('input[type="checkbox"]').all()
                if checkboxes:
                    # For unknown checkbox questions, skip (don't randomly check)
                    continue

                # ── Textarea ──────────────────────────────────────────────────
                textarea = group.locator("textarea").first
                if await textarea.is_visible(timeout=300):
                    existing = await textarea.input_value()
                    if not existing.strip():
                        answer = self._quick_answer(label_text, profile)
                        if answer:
                            await textarea.fill(str(answer))
                        else:
                            # Generic answer for open-ended questions
                            answer = (
                                f"I have {profile.total_experience_years} years of experience "
                                f"with skills in {', '.join(profile.skills[:5])}. "
                                f"I am enthusiastic about this opportunity."
                            )
                            await textarea.fill(answer[:500])
                    continue

                # ── Text / Number input ───────────────────────────────────────
                text_inp = group.locator('input[type="text"], input[type="number"], input:not([type])').first
                if await text_inp.is_visible(timeout=300):
                    existing = await text_inp.input_value()
                    if not existing.strip():
                        answer = self._quick_answer(label_text, profile)
                        if answer:
                            await text_inp.fill(str(answer))
                    continue

            except Exception as e:
                print(f"[Internshala] Custom question fill error: {e}")
                continue

    def _quick_answer(self, label_lower: str, profile) -> Optional[str]:
        """Maps question keywords to profile values."""
        if "experience" in label_lower and "year" in label_lower:
            return str(int(profile.total_experience_years))
        if "notice" in label_lower:
            return str(profile.notice_period_days)
        if "ctc" in label_lower or "salary" in label_lower or "compensation" in label_lower:
            if "current" in label_lower:
                return str(profile.current_ctc_lpa)
            return str(profile.expected_ctc_lpa)
        if "phone" in label_lower or "mobile" in label_lower or "contact" in label_lower:
            return profile.phone
        if "city" in label_lower or "location" in label_lower:
            return profile.city
        if "relocat" in label_lower:
            return "Yes" if profile.willing_to_relocate else "No"
        if "remote" in label_lower:
            return "Yes"
        if "authorized" in label_lower or "eligible" in label_lower:
            return "Yes"
        if "sponsor" in label_lower and "visa" in label_lower:
            return "Yes" if profile.needs_visa_sponsorship else "No"
        if "education" in label_lower or "degree" in label_lower:
            return profile.highest_education
        if "skill" in label_lower:
            return ", ".join(profile.skills[:8])
        if "language" in label_lower:
            return ", ".join(profile.languages)
        return None
