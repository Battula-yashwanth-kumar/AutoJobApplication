# Handles SmartRecruiters ATS apply flow.
#
# Flow:
#   1. Navigate to job page
#   2. Click Apply → form appears (React SPA, same page or new tab)
#   3. Fill: Personal Info → Resume / Social → Cover Letter → Screening Questions
#   4. Submit
#
# No login required — SmartRecruiters guest apply.
# Profile: get_candidate_profile() — RAG knowledge base

import asyncio
import os
import re
from typing import Optional

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile
from app.linkedin.browser import random_delay
from app.apply.question_answerer import answer_question_llm

# ── Apply entry ───────────────────────────────────────────────────────────────
_APPLY_BTN = [
    'button[data-hook="apply-button"]',
    '.sCandidateJobAd-applyBtn',
    'a:has-text("Apply Now")',
    'button:has-text("Apply Now")',
    'button:has-text("Apply")',
]

_ALREADY_APPLIED = [
    'div:has-text("Already Applied")',
    'button[disabled]:has-text("Apply")',
    '.applied-badge',
]

# ── Personal info ─────────────────────────────────────────────────────────────
_FIRST_NAME = 'input[name="firstName"], #firstName, input[placeholder*="First"]'
_LAST_NAME  = 'input[name="lastName"],  #lastName,  input[placeholder*="Last"]'
_EMAIL      = 'input[name="email"],     #email,     input[type="email"]'
_PHONE      = 'input[name="phoneNumber"], #phoneNumber, input[type="tel"]'

# ── Social links ──────────────────────────────────────────────────────────────
_LINKEDIN   = 'input[name="linkedInUrl"],  input[id*="linkedIn"],  input[placeholder*="LinkedIn"]'
_GITHUB     = 'input[name="githubUrl"],    input[id*="github"],    input[placeholder*="GitHub"]'
_PORTFOLIO  = 'input[name="websiteUrl"],   input[id*="website"],   input[placeholder*="Portfolio"]'

# ── Resume / Cover letter ─────────────────────────────────────────────────────
_RESUME_INPUT  = 'input[type="file"]'
_RESUME_ATTACH = 'button:has-text("Upload"), a:has-text("Upload"), .wui-upload button'
_COVER_LETTER  = 'textarea[name="coverLetter"], textarea[id*="cover"], textarea[placeholder*="cover"]'

# ── Custom questions ──────────────────────────────────────────────────────────
_QUESTION_BLOCK = '.cr-form-field, [data-testid*="field"], .wui-field, .custom-field'

# ── Submit ────────────────────────────────────────────────────────────────────
_SUBMIT_BTN = [
    'button[data-hook="submit-btn"]',
    'button[type="submit"]:has-text("Submit")',
    'button:has-text("Send Application")',
    'button:has-text("Apply")',
]

# ── Success ───────────────────────────────────────────────────────────────────
_SUCCESS = [
    'h2:has-text("Application submitted")',
    'div:has-text("Thank you for your application")',
    'div:has-text("Application received")',
    '.success-message',
]

# ── Question classifiers ──────────────────────────────────────────────────────
_RE_WORK_AUTH = re.compile(r"authorized|eligible|right to work|work in",  re.I)
_RE_VISA      = re.compile(r"require.*sponsor|visa sponsor|need.*visa",    re.I)
_RE_RELOCATE  = re.compile(r"relocat",                                     re.I)
_RE_EXP_YEARS = re.compile(r"years.*experience|experience.*years",         re.I)
_RE_SALARY    = re.compile(r"salary|compensation|ctc|expected",            re.I)
_RE_NOTICE    = re.compile(r"notice period|available|when.*start",         re.I)
_RE_LINKEDIN  = re.compile(r"linkedin",                                    re.I)
_RE_GITHUB    = re.compile(r"github",                                      re.I)
_RE_WEBSITE   = re.compile(r"portfolio|website|personal site",             re.I)


class SmartRecruitersHandler(BaseHandler):
    ats_type = "smartrecruiters"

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
                print(f"[SmartRecruiters] Already applied: {job.get('title')}")
                return True

        # Click Apply — may open a new tab
        clicked = False
        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                async with page.context.expect_page() as maybe_page:
                    await btn.click()
                try:
                    new_page = await maybe_page.value
                    await new_page.wait_for_load_state("domcontentloaded")
                    page = new_page
                except Exception:
                    pass  # same-page form
                clicked = True
                print("[SmartRecruiters] Clicked Apply")
                break

        if not clicked:
            print(f"[SmartRecruiters] No Apply button found: {link}")
            return False

        await random_delay(2, 3)
        return await self._fill_and_submit(page, job, profile)

    # ── Form fill ─────────────────────────────────────────────────────────────

    async def _fill_and_submit(self, page: Page, job: dict, profile) -> bool:
        await self._fill_personal_info(page, profile)
        await self._fill_social_links(page, profile)
        await self._upload_resume_sr(page, job)
        await self._fill_cover_letter(page, job)
        await self._fill_questions(page, job, profile)
        return await self._submit(page, job)

    async def _fill_personal_info(self, page: Page, profile) -> None:
        parts = (profile.full_name or "").split(" ", 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")

        for sel, val in [
            (_FIRST_NAME, first),
            (_LAST_NAME,  last),
            (_EMAIL,      getattr(profile, "email", "") or ""),
            (_PHONE,      profile.phone or ""),
        ]:
            if not val:
                continue
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                current = await inp.input_value()
                if not current.strip():
                    await inp.fill(val)
                    await random_delay(0.3, 0.6)

    async def _fill_social_links(self, page: Page, profile) -> None:
        for sel, val in [
            (_LINKEDIN,  getattr(profile, "linkedin_url",  "") or ""),
            (_GITHUB,    getattr(profile, "github_url",    "") or ""),
            (_PORTFOLIO, getattr(profile, "portfolio_url", "") or ""),
        ]:
            if not val:
                continue
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1000):
                current = await inp.input_value()
                if not current.strip():
                    await inp.fill(val)
                    await random_delay(0.2, 0.5)

    async def _upload_resume_sr(self, page: Page, job: dict) -> None:
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[SmartRecruiters] No resume file")
            return

        file_input = page.locator(_RESUME_INPUT).first
        if await file_input.is_visible(timeout=2000):
            try:
                await file_input.set_input_files(resume_path)
                await random_delay(2, 3)
                print(f"[SmartRecruiters] Resume uploaded: {resume_path}")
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
                    print(f"[SmartRecruiters] Resume uploaded via chooser: {resume_path}")
                    return
                except Exception:
                    pass

    async def _fill_cover_letter(self, page: Page, job: dict) -> None:
        cl = page.locator(_COVER_LETTER).first
        if await cl.is_visible(timeout=2000):
            cover = self._generate_cover_letter(job)
            if cover:
                self._last_cover_letter = cover
                await cl.fill(cover[:3000])
                await random_delay(0.5, 1.0)

    async def _fill_questions(self, page: Page, job: dict, profile) -> None:
        blocks = await page.locator(_QUESTION_BLOCK).all()
        for block in blocks:
            try:
                label_el = block.locator("label, .label, span[class*='label']").first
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
                        current = await text_el.input_value()
                        if not current.strip():
                            await text_el.fill(str(text_answer))
                    await random_delay(0.3, 0.5)

            except Exception:
                continue

    def _smart_answer(self, label: str, profile) -> str:
        if _RE_WORK_AUTH.search(label):  return "yes"
        if _RE_VISA.search(label):       return "no"
        if _RE_RELOCATE.search(label):   return "yes" if getattr(profile, "willing_to_relocate", True) else "no"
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
                print(f"[SmartRecruiters] Applied: {job.get('title')}")
                return True

        if any(k in page.url.lower() for k in ["thank", "success", "confirm", "submitted"]):
            print(f"[SmartRecruiters] Applied (URL signal): {job.get('title')}")
            return True

        print(f"[SmartRecruiters] Submission result unclear: {job.get('title')}")
        return False
