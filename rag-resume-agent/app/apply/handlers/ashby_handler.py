# Handles Ashby ATS apply flow.
#
# Flow:
#   1. Navigate to job page
#   2. Go directly to /application URL (or click Apply button)
#   3. Fill single-page form: name, email, phone, social links, resume, custom questions
#   4. Submit
#
# No login required — Ashby guest apply.
# Profile: get_candidate_profile() — RAG knowledge base

import asyncio
import os
import re
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile
from app.apply.question_answerer import answer_question_llm
from app.linkedin.browser import random_delay

# ── Apply entry ───────────────────────────────────────────────────────────────
_APPLY_BTN = [
    'a:has-text("Apply for this job")',
    'a:has-text("Apply Now")',
    '.ashby-job-posting-apply-button',
    'button:has-text("Apply")',
    'a[href*="/application"]',
]

_ALREADY_APPLIED = [
    'div:has-text("You have already applied")',
    'div:has-text("Application submitted")',
]

# ── Personal info ─────────────────────────────────────────────────────────────
_FIRST_NAME = 'input[name="firstName"], input[placeholder*="First name"], input[id*="firstName"]'
_LAST_NAME  = 'input[name="lastName"],  input[placeholder*="Last name"],  input[id*="lastName"]'
_FULL_NAME  = 'input[name="name"],      input[placeholder*="Full name"],  input[id*="fullName"]'
_EMAIL      = 'input[name="email"],     input[type="email"]'
_PHONE      = 'input[name="phone"],     input[type="tel"],                input[placeholder*="Phone"]'

# ── Social links ──────────────────────────────────────────────────────────────
_LINKEDIN  = 'input[name="linkedInUrl"],   input[placeholder*="LinkedIn"]'
_GITHUB    = 'input[name="githubUrl"],     input[placeholder*="GitHub"]'
_PORTFOLIO = 'input[name="portfolioUrl"],  input[placeholder*="Portfolio"], input[placeholder*="Website"]'
_TWITTER   = 'input[name="twitterUrl"],    input[placeholder*="Twitter"]'

# ── Resume / Cover letter ─────────────────────────────────────────────────────
_RESUME_INPUT  = 'input[type="file"]'
_RESUME_LABEL  = 'label:has-text("Resume"), label:has-text("CV"), .ashby-upload-button'
_COVER_LETTER  = 'textarea[name="coverLetter"], textarea[placeholder*="cover"], textarea[placeholder*="Cover"]'

# ── Custom questions ──────────────────────────────────────────────────────────
# Ashby wraps each question in a div with a label + input/select/textarea
_QUESTION_BLOCK = (
    '[data-testid*="application-question"], '
    '.ashby-application-form-question, '
    '[class*="ApplicationFormQuestion"], '
    'div._formField'
)

# ── Submit ────────────────────────────────────────────────────────────────────
_SUBMIT_BTN = [
    'button[type="submit"]:has-text("Submit Application")',
    'button[type="submit"]:has-text("Apply")',
    'button[type="submit"]:has-text("Submit")',
    'button:has-text("Submit Application")',
]

# ── Success ───────────────────────────────────────────────────────────────────
_SUCCESS = [
    'h1:has-text("Application submitted")',
    'h2:has-text("Application submitted")',
    'div:has-text("Thank you for applying")',
    'div:has-text("We\'ve received your application")',
    '.ashby-success',
]

# ── Question classifiers ──────────────────────────────────────────────────────
_RE_WORK_AUTH = re.compile(r"authorized|eligible|right to work|legally",   re.I)
_RE_VISA      = re.compile(r"require.*sponsor|visa.*sponsor|sponsorship",   re.I)
_RE_RELOCATE  = re.compile(r"relocat|willing to move",                      re.I)
_RE_REMOTE    = re.compile(r"remote|work from home|hybrid",                 re.I)
_RE_EXP_YEARS = re.compile(r"years.*experience|experience.*years",          re.I)
_RE_SALARY    = re.compile(r"salary|compensation|ctc|pay",                  re.I)
_RE_NOTICE    = re.compile(r"notice|start date|available",                  re.I)
_RE_LINKEDIN  = re.compile(r"linkedin",                                     re.I)
_RE_GITHUB    = re.compile(r"github",                                       re.I)
_RE_WEBSITE   = re.compile(r"portfolio|personal site|website",              re.I)
_RE_COVER     = re.compile(r"cover letter|why.*interest|why.*role|motivation",re.I)

# EEOC decline keywords
_EEOC_DECLINE = ["prefer not", "decline", "don't wish", "choose not", "no answer", "i don't"]


class AshbyHandler(BaseHandler):
    ats_type = "ashby"

    async def apply(self, job: dict) -> bool:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=False,
                args=["--start-maximized"],
            )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 900},
            )
            page = await context.new_page()
            try:
                return await self._apply_flow(page, job)
            finally:
                await browser.close()

    # ── Main flow ─────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()
        link    = job.get("link", "")

        await page.goto(link, wait_until="domcontentloaded")
        await random_delay(2, 3)

        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Ashby] Already applied: {job.get('title')}")
                return True

        # Try direct /application URL first
        if "/application" not in link:
            app_url = _build_application_url(link)
            if app_url:
                await page.goto(app_url, wait_until="domcontentloaded")
                await random_delay(2, 3)
                # Verify it loaded an apply form
                if not await page.locator('form, input[type="email"]').is_visible(timeout=3000):
                    # Fall back to clicking apply button
                    await page.goto(link, wait_until="domcontentloaded")
                    await random_delay(1, 2)
                    await self._click_apply(page)
        else:
            await self._click_apply(page)

        await random_delay(2, 3)
        return await self._fill_and_submit(page, job, profile)

    async def _click_apply(self, page: Page) -> None:
        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                href = await btn.get_attribute("href") or ""
                if href:
                    await page.goto(href if href.startswith("http") else f"https:{href}",
                                    wait_until="domcontentloaded")
                else:
                    await btn.click()
                    await page.wait_for_load_state("domcontentloaded")
                print("[Ashby] Navigated to apply form")
                return

    # ── Form fill ─────────────────────────────────────────────────────────────

    async def _fill_and_submit(self, page: Page, job: dict, profile) -> bool:
        await self._fill_personal_info(page, profile)
        await self._fill_social_links(page, profile)
        await self._upload_resume_ashby(page)
        await self._fill_cover_letter(page, job)
        await self._fill_custom_questions(page, job, profile)
        return await self._submit(page, job)

    async def _fill_personal_info(self, page: Page, profile) -> None:
        parts = (profile.full_name or "").split(" ", 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")

        # Some Ashby forms use a single name field
        full_inp = page.locator(_FULL_NAME).first
        if await full_inp.is_visible(timeout=1000):
            if not (await full_inp.input_value()).strip():
                await full_inp.fill(profile.full_name or "")
                await random_delay(0.3, 0.6)
        else:
            for sel, val in [(_FIRST_NAME, first), (_LAST_NAME, last)]:
                if not val:
                    continue
                inp = page.locator(sel).first
                if await inp.is_visible(timeout=1000):
                    if not (await inp.input_value()).strip():
                        await inp.fill(val)
                        await random_delay(0.3, 0.5)

        for sel, val in [
            (_EMAIL, getattr(profile, "email", "") or ""),
            (_PHONE, profile.phone or ""),
        ]:
            if not val:
                continue
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1000):
                if not (await inp.input_value()).strip():
                    await inp.fill(val)
                    await random_delay(0.3, 0.5)

    async def _fill_social_links(self, page: Page, profile) -> None:
        for sel, val in [
            (_LINKEDIN,  getattr(profile, "linkedin_url",  "") or ""),
            (_GITHUB,    getattr(profile, "github_url",    "") or ""),
            (_PORTFOLIO, getattr(profile, "portfolio_url", "") or ""),
            (_TWITTER,   getattr(profile, "twitter_url",   "") or ""),
        ]:
            if not val:
                continue
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1000):
                if not (await inp.input_value()).strip():
                    await inp.fill(val)
                    await random_delay(0.2, 0.5)

    async def _upload_resume_ashby(self, page: Page) -> None:
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[Ashby] No resume file")
            return

        file_input = page.locator(_RESUME_INPUT).first
        if await file_input.is_visible(timeout=2000):
            try:
                await file_input.set_input_files(resume_path)
                await random_delay(2, 3)
                print(f"[Ashby] Resume uploaded: {resume_path}")
                return
            except Exception:
                pass

        # Ashby often hides the input; trigger via label click
        label = page.locator(_RESUME_LABEL).first
        if await label.is_visible(timeout=2000):
            try:
                async with page.expect_file_chooser(timeout=5000) as fc_info:
                    await label.click()
                fc = await fc_info.value
                await fc.set_files(resume_path)
                await random_delay(2, 3)
                print(f"[Ashby] Resume uploaded via label: {resume_path}")
            except Exception as e:
                print(f"[Ashby] Resume upload failed: {e}")

    async def _fill_cover_letter(self, page: Page, job: dict) -> None:
        cl = page.locator(_COVER_LETTER).first
        if await cl.is_visible(timeout=2000):
            cover = self._generate_cover_letter(job)
            if cover:
                self._last_cover_letter = cover
                await cl.fill(cover[:3000])
                await random_delay(0.5, 1.0)

    async def _fill_custom_questions(self, page: Page, job: dict, profile) -> None:
        blocks = await page.locator(_QUESTION_BLOCK).all()
        for block in blocks:
            try:
                label_el = block.locator("label, p, span[class*='label']").first
                label    = (await label_el.inner_text()).strip().lower() if await label_el.is_visible(timeout=500) else ""

                # Textarea (cover letter-style or free text)
                textarea = block.locator("textarea").first
                if await textarea.is_visible(timeout=500):
                    if _RE_COVER.search(label):
                        cover = self._generate_cover_letter(job)
                        if cover:
                            self._last_cover_letter = cover
                            await textarea.fill(cover[:3000])
                    else:
                        answer = self._smart_answer(label, profile)
                        if not answer:
                            answer = await answer_question_llm(label, "textarea", None, job, profile)
                        if answer:
                            await textarea.fill(str(answer))
                    await random_delay(0.4, 0.8)
                    continue

                # Select dropdown
                select_el = block.locator("select").first
                if await select_el.is_visible(timeout=500):
                    answer = self._smart_answer(label, profile)
                    if answer:
                        try:
                            await select_el.select_option(label=answer)
                        except Exception:
                            # EEOC: try decline
                            await self._select_decline(select_el)
                    else:
                        await self._select_decline(select_el)
                    await random_delay(0.3, 0.5)
                    continue

                # Radio
                radio_yes = block.locator('input[type="radio"][value="Yes"], label:has-text("Yes")')
                radio_no  = block.locator('input[type="radio"][value="No"],  label:has-text("No")')
                if await radio_yes.is_visible(timeout=500):
                    answer = self._smart_answer(label, profile)
                    await (radio_yes if answer == "yes" else radio_no).first.click()
                    await random_delay(0.3, 0.5)
                    continue

                # Text input
                text_el = block.locator('input[type="text"]').first
                if await text_el.is_visible(timeout=500):
                    answer = self._smart_answer(label, profile)
                    if not answer:
                        answer = await answer_question_llm(label, "text", None, job, profile)
                    if answer:
                        current = await text_el.input_value()
                        if not current.strip():
                            await text_el.fill(str(answer))
                    await random_delay(0.3, 0.5)

            except Exception:
                continue

    async def _select_decline(self, select_el) -> None:
        options = await select_el.locator("option").all()
        for opt in options:
            text = (await opt.inner_text()).strip().lower()
            if any(k in text for k in _EEOC_DECLINE):
                value = await opt.get_attribute("value") or ""
                try:
                    await select_el.select_option(value=value)
                except Exception:
                    pass
                return

    def _smart_answer(self, label: str, profile) -> str:
        if _RE_WORK_AUTH.search(label):  return "yes"
        if _RE_VISA.search(label):       return "no"
        if _RE_RELOCATE.search(label):   return "yes" if getattr(profile, "willing_to_relocate", True) else "no"
        if _RE_REMOTE.search(label):     return "yes"
        if _RE_EXP_YEARS.search(label):  return str(getattr(profile, "total_years_exp", 2))
        if _RE_SALARY.search(label):     return str(getattr(profile, "expected_ctc_lpa", "") or "")
        if _RE_NOTICE.search(label):     return f"{getattr(profile, 'notice_period_days', 30)} days"
        if _RE_LINKEDIN.search(label):   return getattr(profile, "linkedin_url", "") or ""
        if _RE_GITHUB.search(label):     return getattr(profile, "github_url", "") or ""
        if _RE_WEBSITE.search(label):    return getattr(profile, "portfolio_url", "") or ""
        return ""

    async def _submit(self, page: Page, job: dict) -> bool:
        await random_delay(1, 2)
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_load_state("networkidle")
                await random_delay(3, 5)
                break

        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=7000):
                print(f"[Ashby] Applied: {job.get('title')}")
                return True

        if any(k in page.url.lower() for k in ["success", "submitted", "thank", "confirm"]):
            print(f"[Ashby] Applied (URL signal): {job.get('title')}")
            return True

        print(f"[Ashby] Submission unclear: {job.get('title')}")
        return False


def _build_application_url(job_url: str) -> Optional[str]:
    """
    'https://jobs.ashbyhq.com/company/uuid' → 'https://jobs.ashbyhq.com/company/uuid/application'
    Returns None if pattern doesn't match.
    """
    m = re.match(r"(https://jobs\.ashbyhq\.com/[^/]+/[^/?#]+)", job_url, re.IGNORECASE)
    if m:
        return m.group(1).rstrip("/") + "/application"
    return None
