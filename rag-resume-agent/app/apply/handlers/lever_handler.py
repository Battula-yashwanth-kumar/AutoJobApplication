# Handles Lever ATS — guest form, no login required.
#
# Flow:
#   1. Navigate to jobs.lever.co/company/uuid
#   2. Click "Apply for this job" → navigate to /apply
#   3. Fill: name, email, phone, current company, location,
#            LinkedIn, GitHub, portfolio
#   4. Upload resume (required)
#   5. Fill cover letter / additional info textarea
#   6. Fill custom employer questions
#   7. Submit → "Thank you" confirmation
#
# All personal data from candidate_profile.py (RAG knowledge base).

import re
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile, CandidateProfile
from app.linkedin.browser import random_delay
from app.apply.question_answerer import answer_question_llm

# ── Selectors ─────────────────────────────────────────────────────────────────

_APPLY_BTNS = [
    'a.postings-btn:has-text("Apply")',
    'a[href*="/apply"]:has-text("Apply")',
    'a:has-text("Apply for this job")',
    '.template-btn-submit.postings-btn',
    'a.btn:has-text("Apply")',
]
_ALREADY_APPLIED = [
    'p:has-text("already applied")',
    'div:has-text("already submitted")',
    'h2:has-text("already applied")',
]

# Standard Lever form field names — very predictable
_NAME_INPUT      = 'input[name="name"]'
_EMAIL_INPUT     = 'input[name="email"], input[type="email"]'
_PHONE_INPUT     = 'input[name="phone"]'
_ORG_INPUT       = 'input[name="org"], input[placeholder*="company"], input[placeholder*="Company"]'
_LOCATION_INPUT  = 'input[name="location"], input[placeholder*="Location"], input[placeholder*="City"]'
_LINKEDIN_INPUT  = 'input[name="urls[LinkedIn]"], input[placeholder*="LinkedIn"]'
_GITHUB_INPUT    = 'input[name="urls[GitHub]"], input[placeholder*="GitHub"]'
_PORTFOLIO_INPUT = (
    'input[name="urls[Portfolio]"], input[name="urls[Website]"], '
    'input[placeholder*="Portfolio"], input[placeholder*="Website"]'
)

# Resume upload
_RESUME_FILE    = 'input[name="resume"], input#resume-upload-input, input[type="file"]'
_RESUME_BTN     = '.resume-upload-button, button:has-text("Upload Resume"), button:has-text("Attach")'

# Cover letter / additional info
_COVER_SELS = [
    'textarea[name="comments"]',
    'textarea[placeholder*="cover"]',
    'textarea[placeholder*="Cover"]',
    'textarea[placeholder*="Additional"]',
    'textarea[placeholder*="letter"]',
]

# Custom questions
_CUSTOM_Q_CONTAINERS = '.application-question, .custom-question, .lever-custom-section'

# Decline keywords for EEOC-style custom questions
_DECLINE_KEYWORDS = ["prefer not", "decline", "don't wish", "choose not", "no answer", "i don't"]

# Submit
_SUBMIT_BTNS = [
    'button.template-btn-submit',
    'button:has-text("Submit Application")',
    'input[type="submit"]',
    'button[type="submit"]:has-text("Submit")',
]

# Success
_SUCCESS_SIGNALS = [
    'h2:has-text("Thank")',
    'h1:has-text("Thank")',
    '.confirmation-message',
    'p:has-text("successfully submitted")',
    'p:has-text("application has been received")',
    'div:has-text("Thank you for applying")',
]

# ── Question classifiers ───────────────────────────────────────────────────────

_RE_WORK_AUTH = re.compile(r"authorized|eligible|legally\s+allow|right\s+to\s+work", re.I)
_RE_VISA      = re.compile(r"sponsor|require.*visa|need.*work\s+permit", re.I)
_RE_HEAR      = re.compile(r"hear\s+about|find\s+this\s+job|source", re.I)
_RE_SALARY    = re.compile(r"expected\s+salary|desired\s+salary|compensation|expected\s+ctc", re.I)
_RE_EXP_YEARS = re.compile(r"years?\s+of\s+(relevant\s+)?exp|how\s+many\s+years", re.I)
_RE_COVER     = re.compile(r"cover\s+letter|why.*interested|why.*role|why.*company|tell\s+us", re.I)
_RE_RELOCATE  = re.compile(r"reloc|willing\s+to\s+move", re.I)
_RE_NOTICE    = re.compile(r"start\s+date|notice\s+period|available|earliest", re.I)
_RE_LINKEDIN  = re.compile(r"linkedin", re.I)
_RE_GITHUB    = re.compile(r"github", re.I)
_RE_WEBSITE   = re.compile(r"website|portfolio|personal\s+url", re.I)

# ── Module-level helpers ──────────────────────────────────────────────────────

def _name_parts(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split()
    return (parts[0], " ".join(parts[1:])) if len(parts) >= 2 else (full_name, "")


# ── Handler ───────────────────────────────────────────────────────────────────

class LeverHandler(BaseHandler):
    ats_type = "lever"

    async def apply(self, job: dict) -> bool:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 900},
            )
            await context.route(
                "**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf}",
                lambda route: route.abort()
            )
            page = await context.new_page()
            try:
                return await self._apply_flow(page, job)
            finally:
                await browser.close()

    # ── Main flow ─────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()

        await page.goto(job["link"], wait_until="domcontentloaded", timeout=30_000)
        await random_delay(2, 3)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).first.is_visible(timeout=1_500):
                print(f"[Lever] Already applied: {job.get('title')}")
                return True

        # Navigate to /apply if on the job listing page
        if "/apply" not in page.url:
            for sel in _APPLY_BTNS:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2_000):
                    href = await btn.get_attribute("href")
                    if href and "/apply" in href:
                        await page.goto(
                            href if href.startswith("http") else f"https://jobs.lever.co{href}",
                            wait_until="domcontentloaded",
                            timeout=15_000,
                        )
                    else:
                        await btn.click()
                        await page.wait_for_load_state("domcontentloaded", timeout=15_000)
                    await random_delay(1, 2)
                    break

        await self._fill_form(page, job, profile)
        return await self._submit(page, job)

    # ── Form filler ───────────────────────────────────────────────────────────

    async def _fill_form(self, page: Page, job: dict, profile: CandidateProfile):
        first, last = _name_parts(profile.name or "")
        full_name = f"{first} {last}".strip()

        # ── Standard fields ────────────────────────────────────────────────────
        await self._fill_if_empty(page, _NAME_INPUT, full_name)
        await self._fill_if_empty(page, _EMAIL_INPUT, profile.email or "")
        await self._fill_if_empty(page, _PHONE_INPUT, profile.phone or "")
        await self._fill_if_empty(page, _ORG_INPUT, profile.current_company or "")
        await self._fill_if_empty(page, _LOCATION_INPUT, profile.city or "")
        await self._fill_if_empty(page, _LINKEDIN_INPUT, profile.linkedin_url or "")
        await self._fill_if_empty(page, _GITHUB_INPUT, profile.github_url or "")
        await self._fill_if_empty(page, _PORTFOLIO_INPUT, profile.portfolio_url or "")

        # ── Resume upload ──────────────────────────────────────────────────────
        await self._upload_resume_lever(page)

        # ── Cover letter / additional info ─────────────────────────────────────
        for sel in _COVER_SELS:
            ta = page.locator(sel).first
            if await ta.is_visible(timeout=1_500):
                current = await ta.input_value()
                if not current.strip():
                    cl = self._generate_cover_letter(job)
                    self._last_cover_letter = cl
                    if cl:
                        await ta.click()
                        await ta.fill(cl[:3000])
                        await random_delay(0.5, 1.0)
                break

        # ── Custom employer questions ──────────────────────────────────────────
        await self._fill_custom_questions(page, job, profile)

    async def _upload_resume_lever(self, page: Page) -> bool:
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[Lever] No resume in temp/ — skipping upload")
            return False

        # Direct file input
        file_inp = page.locator(_RESUME_FILE).first
        try:
            if await file_inp.is_visible(timeout=2_000):
                await file_inp.set_input_files(resume_path)
                await random_delay(1, 2)
                print(f"[Lever] Resume uploaded: {resume_path}")
                return True
        except Exception:
            pass

        # Fallback: upload button → file chooser
        upload_btn = page.locator(_RESUME_BTN).first
        try:
            if await upload_btn.is_visible(timeout=2_000):
                async with page.expect_file_chooser() as fc_info:
                    await upload_btn.click()
                fc = await fc_info.value
                await fc.set_files(resume_path)
                await random_delay(1, 2)
                print(f"[Lever] Resume uploaded via chooser: {resume_path}")
                return True
        except Exception as e:
            print(f"[Lever] Resume upload failed: {e}")

        return False

    async def _fill_custom_questions(
        self, page: Page, job: dict, profile: CandidateProfile
    ):
        """Fill employer-specific custom questions by label text classification."""
        containers = await page.locator(_CUSTOM_Q_CONTAINERS).all()

        for container in containers:
            try:
                if not await container.is_visible(timeout=300):
                    continue

                label_el = container.locator("label, legend").first
                label = (
                    (await label_el.inner_text()).strip()
                    if await label_el.is_visible(timeout=300)
                    else ""
                )

                # ── <select> dropdown ─────────────────────────────────────────
                sel_el = container.locator("select").first
                if await sel_el.is_visible(timeout=300):
                    answer = self._classify_select(label, profile)
                    if answer:
                        options = await sel_el.locator("option").all()
                        matched = False
                        for opt in options:
                            if answer.lower() in (await opt.inner_text()).strip().lower():
                                value = await opt.get_attribute("value")
                                if value:
                                    await sel_el.select_option(value=value)
                                    await random_delay(0.2, 0.4)
                                    matched = True
                                    break
                        # Fallback to decline for unclassified EEOC dropdowns
                        if not matched:
                            for opt in options:
                                opt_text = (await opt.inner_text()).strip().lower()
                                if any(kw in opt_text for kw in _DECLINE_KEYWORDS):
                                    value = await opt.get_attribute("value")
                                    if value:
                                        await sel_el.select_option(value=value)
                                        break
                    continue

                # ── <textarea> ────────────────────────────────────────────────
                ta_el = container.locator("textarea").first
                if await ta_el.is_visible(timeout=300):
                    current = await ta_el.input_value()
                    if not current.strip():
                        answer = self._classify_textarea(label, job, profile)
                        if not answer:
                            answer = await answer_question_llm(label, "textarea", None, job, profile)
                        if answer:
                            await ta_el.click()
                            await ta_el.fill(str(answer)[:2000])
                            await random_delay(0.3, 0.5)
                    continue

                # ── text / url / number <input> ───────────────────────────────
                inp_el = container.locator(
                    'input[type="text"], input[type="url"], input[type="number"]'
                ).first
                if await inp_el.is_visible(timeout=300):
                    current = await inp_el.input_value()
                    if not current.strip():
                        answer = self._classify_text(label, profile)
                        if not answer:
                            answer = await answer_question_llm(label, "text", None, job, profile)
                        if answer:
                            await inp_el.fill(answer)
                            await random_delay(0.2, 0.4)

            except Exception:
                continue

    async def _submit(self, page: Page, job: dict) -> bool:
        await random_delay(1.0, 2.0)

        for sel in _SUBMIT_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3_000):
                await btn.click()
                await page.wait_for_load_state("networkidle", timeout=20_000)
                await random_delay(2, 3)
                break

        for sel in _SUCCESS_SIGNALS:
            if await page.locator(sel).first.is_visible(timeout=5_000):
                print(f"[Lever] Submitted: {job.get('title')} @ {job.get('company')}")
                return True

        print("[Lever] Success signal not detected — result unclear")
        return False

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _fill_if_empty(self, page: Page, selector: str, value: str):
        if not value:
            return
        try:
            el = page.locator(selector).first
            if await el.is_visible(timeout=1_000):
                current = await el.input_value()
                if not current.strip():
                    await el.click(click_count=3)
                    await el.fill(value)
                    await random_delay(0.2, 0.4)
        except Exception:
            pass

    def _classify_text(self, label: str, profile: CandidateProfile) -> Optional[str]:
        if _RE_EXP_YEARS.search(label):
            return str(int(profile.total_experience_years or 0))
        if _RE_SALARY.search(label):
            return str(int((profile.expected_ctc_lpa or 0) * 100_000))
        if _RE_LINKEDIN.search(label):
            return profile.linkedin_url or ""
        if _RE_GITHUB.search(label):
            return profile.github_url or ""
        if _RE_WEBSITE.search(label):
            return profile.portfolio_url or profile.github_url or ""
        if _RE_NOTICE.search(label):
            days = profile.notice_period_days or 0
            return "Immediately" if days == 0 else f"{days} days"
        return None

    def _classify_textarea(self, label: str, job: dict, profile: CandidateProfile) -> Optional[str]:
        if _RE_COVER.search(label):
            if not self._last_cover_letter:
                self._last_cover_letter = self._generate_cover_letter(job)
            return self._last_cover_letter[:2000]
        return None

    def _classify_select(self, label: str, profile: CandidateProfile) -> Optional[str]:
        if _RE_WORK_AUTH.search(label):
            return "Yes"
        if _RE_VISA.search(label):
            return "No" if not profile.needs_visa_sponsorship else "Yes"
        if _RE_RELOCATE.search(label):
            return "Yes" if profile.willing_to_relocate else "No"
        if _RE_HEAR.search(label):
            return "LinkedIn"
        return None
