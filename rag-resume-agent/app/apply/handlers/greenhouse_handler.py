# Handles Greenhouse ATS — guest form, no login required.
#
# Flow:
#   1. Navigate to job URL (boards.greenhouse.io/company/jobs/id)
#   2. Click "Apply for this job" → expand or navigate to /applications/new
#   3. Fill standard fields: name, email, phone, location, LinkedIn, website
#   4. Upload resume (required) + optional cover letter textarea
#   5. Fill custom employer questions by label-text classification
#   6. Select "Decline to answer" on all EEOC demographic sections
#   7. Submit → confirm "Thank you" page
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
    '#apply_button',
    'a:has-text("Apply for this job")',
    'a:has-text("Apply Now")',
    'button:has-text("Apply for this job")',
    '.apply-button',
    'a.btn-primary:has-text("Apply")',
]
_ALREADY_APPLIED = [
    'div:has-text("already applied")',
    'p:has-text("already submitted")',
    'h3:has-text("already applied")',
]

# Standard named fields
_FIRST_NAME_SELS = [
    'input#first_name',
    'input[name*="first_name"]',
    'input[placeholder*="First name"]',
]
_LAST_NAME_SELS = [
    'input#last_name',
    'input[name*="last_name"]',
    'input[placeholder*="Last name"]',
]
_EMAIL_SELS = [
    'input#email',
    'input[name*="email"]',
    'input[type="email"]',
]
_PHONE_SELS = [
    'input#phone',
    'input[name*="phone"]',
    'input[placeholder*="Phone"]',
]
_LOCATION_SELS = [
    'input#job_application_location',
    'input[name*="location"]',
    'input[id*="location"]',
    'input[placeholder*="City"]',
]
_LINKEDIN_SELS = [
    'input[id*="linkedin"]',
    'input[name*="linkedin"]',
    'input[placeholder*="LinkedIn"]',
]
_WEBSITE_SELS = [
    'input[id*="website"]',
    'input[id*="portfolio"]',
    'input[id*="github"]',
    'input[name*="website"]',
    'input[placeholder*="Website"]',
    'input[placeholder*="Portfolio"]',
    'input[placeholder*="GitHub"]',
]

# Resume upload
_RESUME_INPUTS = [
    'input#resume',
    'input[name="resume"]',
    'input[type="file"][accept*="pdf"]',
    'input[type="file"]',
]
_RESUME_ALT_BTNS = [
    'a:has-text("Attach")',
    'label:has-text("Attach")',
    'button:has-text("Attach resume")',
    '.attach-resume',
]

# Cover letter textarea (optional)
_COVER_TEXTAREA_SELS = [
    'textarea#cover_letter',
    'textarea[name*="cover"]',
    'textarea[placeholder*="cover"]',
    'textarea[placeholder*="Cover"]',
]

# Custom question containers
_QUESTION_CONTAINERS = '.field, .custom-field, .application-question'

# EEOC demographic selects
_EEOC_SELECTS = (
    'select[name*="demographic"], select[id*="demographic"], '
    '.eeoc-fields select, #demographic_questions select, '
    '.voluntary-demographic select'
)
_DECLINE_KEYWORDS = [
    "decline", "don't wish", "prefer not", "not wish", "choose not", "no answer", "i don't"
]

# Submit
_SUBMIT_BTNS = [
    'input[type="submit"]',
    'button[type="submit"]',
    'button:has-text("Submit Application")',
    'input[value*="Submit"]',
    'button:has-text("Submit")',
]

# Success
_SUCCESS_SIGNALS = [
    'h1:has-text("Thank")',
    'h2:has-text("Thank")',
    'p:has-text("application has been received")',
    'p:has-text("successfully submitted")',
    '.confirmation-message',
    '#confirmation',
    'div:has-text("Thank you for applying")',
]

# ── Question classifiers ───────────────────────────────────────────────────────

_RE_WORK_AUTH = re.compile(r"authorized|eligible|legally\s+allow|right\s+to\s+work", re.I)
_RE_VISA      = re.compile(r"sponsor|require.*visa|need.*work\s+permit", re.I)
_RE_NOTICE    = re.compile(r"start\s+date|notice\s+period|available|earliest", re.I)
_RE_HEAR      = re.compile(r"hear\s+about|find\s+this\s+job|learn\s+about|source", re.I)
_RE_SALARY    = re.compile(r"expected\s+salary|desired\s+salary|compensation|expected\s+ctc", re.I)
_RE_EXP_YEARS = re.compile(r"years?\s+of\s+(relevant\s+)?exp|how\s+many\s+years", re.I)
_RE_LINKEDIN  = re.compile(r"linkedin", re.I)
_RE_GITHUB    = re.compile(r"github", re.I)
_RE_WEBSITE   = re.compile(r"website|portfolio|personal\s+url", re.I)
_RE_COVER     = re.compile(r"cover\s+letter|why.*interested|why.*role|why.*company|personal\s+statement", re.I)
_RE_RELOCATE  = re.compile(r"reloc|willing\s+to\s+move", re.I)
_RE_GENDER    = re.compile(r"\bgender\b|\bsex\b", re.I)
_RE_ETHNICITY = re.compile(r"ethnic|race|racial|hispanic", re.I)
_RE_DISABILITY= re.compile(r"disabilit", re.I)
_RE_VETERAN   = re.compile(r"veteran|military", re.I)

# ── Module-level helpers ──────────────────────────────────────────────────────

def _name_parts(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split()
    return (parts[0], " ".join(parts[1:])) if len(parts) >= 2 else (full_name, "")


# ── Handler ───────────────────────────────────────────────────────────────────

class GreenhouseHandler(BaseHandler):
    ats_type = "greenhouse"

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
                print(f"[Greenhouse] Already applied: {job.get('title')}")
                return True

        # Navigate to form if on the job listing page
        if "/applications/new" not in page.url:
            for sel in _APPLY_BTNS:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2_000):
                    async with page.expect_navigation(wait_until="domcontentloaded", timeout=15_000):
                        await btn.click()
                    await random_delay(1, 2)
                    break

        await self._fill_standard_fields(page, profile)
        await self._upload_resume_greenhouse(page, job)
        await self._fill_custom_questions(page, job, profile)
        await self._handle_eeoc(page)
        return await self._submit(page, job)

    # ── Field fillers ─────────────────────────────────────────────────────────

    async def _fill_standard_fields(self, page: Page, profile: CandidateProfile):
        first, last = _name_parts(profile.name or "")
        await self._try_fill(page, _FIRST_NAME_SELS, first)
        await self._try_fill(page, _LAST_NAME_SELS, last)
        await self._try_fill(page, _EMAIL_SELS, profile.email or "")
        await self._try_fill(page, _PHONE_SELS, profile.phone or "")
        await self._try_fill(page, _LOCATION_SELS, profile.city or "")
        await self._try_fill(page, _LINKEDIN_SELS, profile.linkedin_url or "")
        await self._try_fill(
            page, _WEBSITE_SELS,
            profile.portfolio_url or profile.github_url or ""
        )

    async def _upload_resume_greenhouse(self, page: Page, job: dict):
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[Greenhouse] No resume in temp/ — skipping upload")
            return

        # Direct file input
        for sel in _RESUME_INPUTS:
            inp = page.locator(sel).first
            try:
                if await inp.is_visible(timeout=1_500):
                    await inp.set_input_files(resume_path)
                    await random_delay(1, 2)
                    print(f"[Greenhouse] Resume uploaded: {resume_path}")
                    break
            except Exception:
                continue
        else:
            # Attach button → file chooser
            for sel in _RESUME_ALT_BTNS:
                btn = page.locator(sel).first
                try:
                    if await btn.is_visible(timeout=1_500):
                        async with page.expect_file_chooser() as fc_info:
                            await btn.click()
                        fc = await fc_info.value
                        await fc.set_files(resume_path)
                        await random_delay(1, 2)
                        print(f"[Greenhouse] Resume uploaded via file chooser")
                        break
                except Exception:
                    continue

        # Cover letter textarea (optional — fills if present)
        for sel in _COVER_TEXTAREA_SELS:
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

    async def _fill_custom_questions(
        self, page: Page, job: dict, profile: CandidateProfile
    ):
        """Iterate every .field container, classify its label, fill the input."""
        containers = await page.locator(_QUESTION_CONTAINERS).all()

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

                # Skip EEOC fields — handled by _handle_eeoc
                if any(r.search(label) for r in (_RE_GENDER, _RE_ETHNICITY, _RE_DISABILITY, _RE_VETERAN)):
                    continue

                # ── <select> dropdown ─────────────────────────────────────────
                sel_el = container.locator("select").first
                if await sel_el.is_visible(timeout=300):
                    answer = self._classify_select(label, profile)
                    if answer:
                        options = await sel_el.locator("option").all()
                        for opt in options:
                            if answer.lower() in (await opt.inner_text()).strip().lower():
                                value = await opt.get_attribute("value")
                                if value:
                                    await sel_el.select_option(value=value)
                                    await random_delay(0.2, 0.5)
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
                            await random_delay(0.3, 0.6)
                    continue

                # ── text / number <input> ─────────────────────────────────────
                inp_el = container.locator(
                    'input[type="text"], input[type="number"], input[type="url"], '
                    'input:not([type="file"]):not([type="hidden"])'
                    ':not([type="radio"]):not([type="checkbox"])'
                ).first
                if await inp_el.is_visible(timeout=300):
                    current = await inp_el.input_value()
                    if not current.strip():
                        answer = self._classify_text(label, job, profile)
                        if not answer:
                            answer = await answer_question_llm(label, "text", None, job, profile)
                        if answer:
                            await inp_el.fill(str(answer))
                            await random_delay(0.2, 0.5)

            except Exception:
                continue

    async def _handle_eeoc(self, page: Page):
        """Select 'Decline to answer' on all EEOC demographic dropdowns."""
        eeoc_sels = await page.locator(_EEOC_SELECTS).all()
        for sel_el in eeoc_sels:
            try:
                if not await sel_el.is_visible(timeout=300):
                    continue
                options = await sel_el.locator("option").all()
                for opt in options:
                    opt_text = (await opt.inner_text()).strip().lower()
                    if any(kw in opt_text for kw in _DECLINE_KEYWORDS):
                        value = await opt.get_attribute("value")
                        if value is not None:
                            await sel_el.select_option(value=value)
                            await random_delay(0.2, 0.4)
                            break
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
                print(f"[Greenhouse] Submitted: {job.get('title')} @ {job.get('company')}")
                return True

        print("[Greenhouse] Success signal not detected — result unclear")
        return False

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _try_fill(self, page: Page, selectors: list[str], value: str):
        """Try each selector in order, fill the first visible empty field."""
        if not value:
            return
        for sel in selectors:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=1_000):
                    current = await el.input_value()
                    if not current.strip():
                        await el.click(click_count=3)
                        await el.fill(value)
                        await random_delay(0.2, 0.4)
                    return
            except Exception:
                continue

    def _classify_text(self, label: str, job: dict, profile: CandidateProfile) -> Optional[str]:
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
