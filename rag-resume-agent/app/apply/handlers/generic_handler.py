# Best-effort fallback handler for ATS platforms not specifically supported.
#
# Strategy:
#   1. Find and click an Apply button (many common patterns)
#   2. Walk every <input>, <select>, <textarea> visible in the form
#   3. Classify each field by name / id / placeholder / associated label text
#   4. Fill with the matching profile value
#   5. Upload resume to any file input
#   6. Submit via any submit button
#
# Accuracy is lower than dedicated handlers — use as a last resort.
# Profile: get_candidate_profile() — RAG knowledge base

import asyncio
import os
import re
from typing import Optional

from playwright.async_api import Page, async_playwright, Locator

from app.apply.base_handler import BaseHandler
from app.apply.smart_apply_mixin import SmartApplyMixin
from app.apply.candidate_profile import get_candidate_profile
from app.apply.question_answerer import answer_question_llm
from app.linkedin.browser import random_delay

# ── Apply button candidates (ordered by specificity) ─────────────────────────
_APPLY_BTNS = [
    'a:has-text("Apply Now")',
    'button:has-text("Apply Now")',
    'a:has-text("Apply for this Job")',
    'button:has-text("Apply for this Job")',
    'a:has-text("Apply")',
    'button:has-text("Apply")',
    'input[value="Apply Now"]',
    'input[value="Apply"]',
    'a[id*="apply"]',
    'button[id*="apply"]',
    '[class*="apply-btn"]',
    '[class*="applyBtn"]',
    '[class*="apply_button"]',
]

# ── Already applied signals ───────────────────────────────────────────────────
_ALREADY_APPLIED = [
    'div:has-text("Already Applied")',
    'div:has-text("You have already applied")',
    'span:has-text("Applied")',
    'button[disabled]:has-text("Apply")',
]

# ── Submit button candidates ──────────────────────────────────────────────────
_SUBMIT_BTNS = [
    'button[type="submit"]',
    'input[type="submit"]',
    'button:has-text("Submit")',
    'button:has-text("Send Application")',
    'button:has-text("Apply")',
    'input[value="Submit"]',
]

# ── Success signals ───────────────────────────────────────────────────────────
_SUCCESS_TEXT = [
    "application submitted",
    "thank you for applying",
    "thank you for your application",
    "application received",
    "successfully applied",
    "your application has been",
]
_SUCCESS_URL_KEYS = ["success", "thank", "confirm", "submitted", "complete"]

# ── Field name → profile attribute map ────────────────────────────────────────
# Checked against: input name, input id, input placeholder (all lowercased)
_FIELD_MAP: list[tuple[re.Pattern, str]] = [
    (re.compile(r"first.?name|fname|given.?name",    re.I), "first_name"),
    (re.compile(r"last.?name|lname|surname|family",   re.I), "last_name"),
    (re.compile(r"^name$|full.?name|your.?name",      re.I), "full_name"),
    (re.compile(r"email",                              re.I), "email"),
    (re.compile(r"phone|mobile|tel",                   re.I), "phone"),
    (re.compile(r"city|location",                      re.I), "city"),
    (re.compile(r"linkedin",                           re.I), "linkedin_url"),
    (re.compile(r"github",                             re.I), "github_url"),
    (re.compile(r"portfolio|website|personal.?site",   re.I), "portfolio_url"),
    (re.compile(r"twitter",                            re.I), "twitter_url"),
    (re.compile(r"cover.?letter|cover.?note",          re.I), "cover_letter"),
    (re.compile(r"salary|ctc|compensation",            re.I), "expected_ctc_lpa"),
    (re.compile(r"notice.?period",                     re.I), "notice_period_days"),
    (re.compile(r"years.?exp|experience",              re.I), "total_years_exp"),
    (re.compile(r"linkedin",                           re.I), "linkedin_url"),
]

# ── Work-auth / visa regex ────────────────────────────────────────────────────
_RE_WORK_AUTH = re.compile(r"authorized|eligible|right to work|legally",  re.I)
_RE_VISA      = re.compile(r"require.*sponsor|visa.*sponsor|sponsorship",  re.I)
_RE_RELOCATE  = re.compile(r"relocat",                                     re.I)

# EEOC decline keywords
_EEOC_DECLINE = ["prefer not", "decline", "don't wish", "choose not", "no answer"]


class GenericHandler(SmartApplyMixin, BaseHandler):
    ats_type = "generic"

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
                print(f"[Generic] Already applied: {job.get('title')}")
                return True

        cover = self._generate_cover_letter(job)
        self._last_cover_letter = cover or ""

        # Smart flow — primary strategy (handles unknown page structures)
        success = await self._smart_flow(
            page,
            goal=(
                f"Apply for the job '{job.get('title','')}' at '{job.get('company','')}'. "
                "Find and click the Apply button if present. Fill all required fields with "
                "the candidate info from context. Upload resume if a file input is shown. "
                "Submit the application. Respond done when submitted or if already applied."
            ),
            context={
                "full_name":        getattr(profile, "full_name", ""),
                "email":            getattr(profile, "email", ""),
                "phone":            getattr(profile, "phone", ""),
                "city":             getattr(profile, "city", ""),
                "linkedin_url":     getattr(profile, "linkedin_url", ""),
                "github_url":       getattr(profile, "github_url", ""),
                "years_experience": str(getattr(profile, "total_years_exp", 2)),
                "notice_period":    f"{getattr(profile, 'notice_period_days', 30)} days",
                "expected_salary":  str(getattr(profile, "expected_ctc_lpa", "")),
            },
            max_steps=25,
        )
        if success:
            return True

        # Fallback: traditional field-by-field form fill
        print("[Generic] Smart flow did not complete — trying traditional fill")
        if not await self._form_is_visible(page):
            if not await self._click_apply(page):
                if not await self._form_is_visible(page):
                    print(f"[Generic] No apply entry point found: {link}")
                    return False
            await page.wait_for_load_state("networkidle")
            await random_delay(2, 3)

        return await self._fill_and_submit(page, job, profile)

    async def _form_is_visible(self, page: Page) -> bool:
        try:
            if await page.locator('form').count() > 0:
                return True
        except Exception:
            pass
        try:
            return await page.locator('input[type="email"]').first.is_visible(timeout=1000)
        except Exception:
            return False

    async def _click_apply(self, page: Page) -> bool:
        for sel in _APPLY_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                print(f"[Generic] Clicked: {sel}")
                return True
        return False

    # ── Fill form ─────────────────────────────────────────────────────────────

    async def _fill_and_submit(self, page: Page, job: dict, profile) -> bool:
        # Build value lookup from profile
        values = _build_value_map(profile, job, self._generate_cover_letter)

        # Walk all text inputs
        inputs = await page.locator(
            'input[type="text"], input[type="email"], input[type="tel"], '
            'input[type="url"], input:not([type])'
        ).all()
        for inp in inputs:
            await self._fill_input(page, inp, values)

        # Walk all textareas
        textareas = await page.locator("textarea").all()
        for ta in textareas:
            await self._fill_textarea(page, ta, values, job)

        # Walk all selects
        selects = await page.locator("select").all()
        for sel_el in selects:
            await self._fill_select(page, sel_el, profile)

        # File inputs → resume
        file_inputs = await page.locator('input[type="file"]').all()
        for fi in file_inputs:
            await self._upload_resume_generic(page, fi)

        # Radio yes/no questions
        await self._handle_radios(page, profile)

        return await self._submit(page, job)

    # ── Per-field fill ────────────────────────────────────────────────────────

    async def _fill_input(self, page: Page, inp: Locator, values: dict) -> None:
        try:
            if not await inp.is_visible(timeout=500):
                return
            current = await inp.input_value()
            if current.strip():
                return  # already filled (e.g., pre-populated)

            key = await _classify_input(inp)
            if key and key in values and values[key]:
                await inp.fill(str(values[key]))
                await random_delay(0.2, 0.5)
            elif not key:
                label = await _get_label(inp)
                if label:
                    llm_ans = await answer_question_llm(label, "text", None, {}, None)
                    if llm_ans:
                        await inp.fill(llm_ans)
                        await random_delay(0.2, 0.5)
        except Exception:
            pass

    async def _fill_textarea(self, page: Page, ta: Locator, values: dict, job: dict) -> None:
        try:
            if not await ta.is_visible(timeout=500):
                return
            current = await ta.input_value()
            if current.strip():
                return

            key = await _classify_input(ta)
            if key == "cover_letter":
                cover = values.get("cover_letter", "")
                if cover:
                    self._last_cover_letter = cover
                    await ta.fill(cover[:3000])
                    await random_delay(0.5, 1.0)
            elif key and key in values and values[key]:
                await ta.fill(str(values[key]))
                await random_delay(0.3, 0.6)
            elif not key:
                label = await _get_label(ta)
                if label:
                    llm_ans = await answer_question_llm(label, "textarea", None, job, None)
                    if llm_ans:
                        self._last_cover_letter = llm_ans
                        await ta.fill(llm_ans[:3000])
                        await random_delay(0.5, 1.0)
        except Exception:
            pass

    async def _fill_select(self, page: Page, sel_el: Locator, profile) -> None:
        try:
            if not await sel_el.is_visible(timeout=500):
                return

            label = await _get_label(sel_el)
            options = await sel_el.locator("option").all()
            option_texts = [
                (await o.inner_text()).strip().lower()
                for o in options
            ]

            # Work auth → Yes
            if _RE_WORK_AUTH.search(label):
                for text in option_texts:
                    if "yes" in text:
                        await sel_el.select_option(label=text)
                        return

            # Visa sponsorship → No
            if _RE_VISA.search(label):
                for text in option_texts:
                    if "no" in text:
                        await sel_el.select_option(label=text)
                        return

            # Relocation
            if _RE_RELOCATE.search(label):
                target = "yes" if getattr(profile, "willing_to_relocate", True) else "no"
                for text in option_texts:
                    if target in text:
                        await sel_el.select_option(label=text)
                        return

            # EEOC/demographic — prefer decline
            for text in option_texts:
                if any(k in text for k in _EEOC_DECLINE):
                    await sel_el.select_option(label=text)
                    return

        except Exception:
            pass

    async def _upload_resume_generic(self, page: Page, fi: Locator) -> None:
        resume_path = self._get_resume_path()
        if not resume_path:
            return
        try:
            if await fi.is_visible(timeout=1000):
                await fi.set_input_files(resume_path)
                await random_delay(2, 3)
                print(f"[Generic] Resume uploaded: {resume_path}")
            else:
                # Hidden input — trigger via file chooser on surrounding area
                async with page.expect_file_chooser(timeout=3000) as fc_info:
                    await fi.evaluate("el => el.click()")
                fc = await fc_info.value
                await fc.set_files(resume_path)
                await random_delay(2, 3)
                print(f"[Generic] Resume uploaded via chooser: {resume_path}")
        except Exception:
            pass

    async def _handle_radios(self, page: Page, profile) -> None:
        """Find radio-button questions and answer yes/no based on label."""
        radio_groups = await page.locator('[role="radiogroup"], fieldset').all()
        for group in radio_groups:
            try:
                legend = group.locator("legend, label").first
                label  = (await legend.inner_text()).strip().lower() if await legend.is_visible(timeout=500) else ""

                if _RE_WORK_AUTH.search(label):
                    yes_opt = group.locator('input[type="radio"][value="Yes"], label:has-text("Yes")')
                    if await yes_opt.is_visible(timeout=500):
                        await yes_opt.first.click()
                elif _RE_VISA.search(label):
                    no_opt = group.locator('input[type="radio"][value="No"], label:has-text("No")')
                    if await no_opt.is_visible(timeout=500):
                        await no_opt.first.click()
                elif _RE_RELOCATE.search(label):
                    target = "Yes" if getattr(profile, "willing_to_relocate", True) else "No"
                    opt = group.locator(f'input[type="radio"][value="{target}"], label:has-text("{target}")')
                    if await opt.is_visible(timeout=500):
                        await opt.first.click()
                await random_delay(0.2, 0.4)
            except Exception:
                continue

    # ── Submit ────────────────────────────────────────────────────────────────

    async def _submit(self, page: Page, job: dict) -> bool:
        await random_delay(1, 2)
        submitted = False
        for sel in _SUBMIT_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                submitted = True
                await page.wait_for_load_state("networkidle")
                await random_delay(3, 5)
                break

        if not submitted:
            print(f"[Generic] No submit button found: {job.get('title')}")
            return False

        page_text = (await page.inner_text("body")).lower()
        if any(k in page_text for k in _SUCCESS_TEXT):
            print(f"[Generic] Applied: {job.get('title')}")
            return True

        if any(k in page.url.lower() for k in _SUCCESS_URL_KEYS):
            print(f"[Generic] Applied (URL signal): {job.get('title')}")
            return True

        print(f"[Generic] Submission result unclear: {job.get('title')}")
        return False


# ── Module-level helpers ──────────────────────────────────────────────────────

def _build_value_map(profile, job: dict, cover_fn) -> dict:
    """Flatten profile into a string dict keyed by _FIELD_MAP attribute names."""
    parts = (profile.full_name or "").split(" ", 1)
    cover = ""
    try:
        cover = cover_fn(job)
    except Exception:
        pass

    return {
        "first_name":       parts[0],
        "last_name":        parts[1] if len(parts) > 1 else "",
        "full_name":        profile.full_name or "",
        "email":            getattr(profile, "email", "") or "",
        "phone":            profile.phone or "",
        "city":             profile.city or "",
        "linkedin_url":     getattr(profile, "linkedin_url",  "") or "",
        "github_url":       getattr(profile, "github_url",    "") or "",
        "portfolio_url":    getattr(profile, "portfolio_url", "") or "",
        "twitter_url":      getattr(profile, "twitter_url",   "") or "",
        "cover_letter":     cover,
        "expected_ctc_lpa": str(getattr(profile, "expected_ctc_lpa", "") or ""),
        "notice_period_days": f"{getattr(profile, 'notice_period_days', 30)} days",
        "total_years_exp":  str(getattr(profile, "total_years_exp", 2)),
    }


async def _classify_input(el: Locator) -> Optional[str]:
    """Return the _FIELD_MAP key that best matches this element."""
    try:
        name  = (await el.get_attribute("name")        or "").lower()
        id_   = (await el.get_attribute("id")          or "").lower()
        ph    = (await el.get_attribute("placeholder") or "").lower()
        label = await _get_label(el)
        combined = f"{name} {id_} {ph} {label}"

        for pattern, key in _FIELD_MAP:
            if pattern.search(combined):
                return key
    except Exception:
        pass
    return None


async def _get_label(el: Locator) -> str:
    """Resolve the visible label text for an input via for= attribute or ancestor."""
    try:
        el_id = await el.get_attribute("id")
        if el_id:
            label = el.page.locator(f'label[for="{el_id}"]')
            if await label.is_visible(timeout=300):
                return (await label.inner_text()).strip().lower()
        # Fallback: nearest ancestor label
        ancestor = el.locator("xpath=ancestor::label[1]")
        if await ancestor.is_visible(timeout=300):
            return (await ancestor.inner_text()).strip().lower()
    except Exception:
        pass
    return ""
