# Handles Naukri Quick Apply (the modal that appears when clicking Apply
# on a logged-in Naukri session).
#
# Flow:
#   1. Launch browser with persistent Naukri profile (data/naukri_profile/)
#   2. Ensure logged in — auto-login if NAUKRI_EMAIL + NAUKRI_PASSWORD set
#   3. Navigate to job URL
#   4. Click Apply → detect Quick Apply modal vs redirect to company site
#   5. Fill modal: Current CTC, Expected CTC, Notice Period, Location, Cover Note
#   6. Submit → confirm success toast/redirect
#
# All personal data comes from candidate_profile.py (RAG knowledge base).
# No hardcoded defaults.

import asyncio
import importlib
import os

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.smart_apply_mixin import SmartApplyMixin
from app.apply.candidate_profile import get_candidate_profile
from app.apply.account_store import get_email, get_password
from app.linkedin.browser import random_delay

# ── Profile paths ──────────────────────────────────────────────────────────────
_PROFILE_DIR  = "data/naukri_profile"
_LOGIN_URL    = "https://www.naukri.com/nlogin/login"
_FEED_CHECK   = "https://www.naukri.com/"

# ── Selectors ─────────────────────────────────────────────────────────────────

# Already applied
_ALREADY_APPLIED = [
    '.applied-widget',
    'button:has-text("Already Applied")',
    'span:has-text("Applied")',
    '.applyBtnWrapper.applied',
]

# Apply button (on the job detail page)
_APPLY_BTN = [
    'button[type="button"]:has-text("Apply")',
    'a.apply-button',
    '.apply-widget button',
    'div.noQAlm button',
    '#apply-button',
    'button.applyButton',
]

# Quick Apply modal container
_MODAL = [
    '.quick-apply-popup',
    '.apply-popup',
    '#quick-apply-modal',
    '.pop-up-in-overlay',
    '.applyIndia',
]

# Modal form fields
_CURRENT_LOCATION = [
    'input[placeholder*="Current Location"]',
    'input[id*="location"]',
    'input[name*="location"]',
]
_CURRENT_CTC = [
    'input[placeholder*="Current CTC"]',
    'input[id*="currentCtc"]',
    'input[name*="currentCtc"]',
]
_EXPECTED_CTC = [
    'input[placeholder*="Expected CTC"]',
    'input[id*="expectedCtc"]',
    'input[name*="expectedCtc"]',
]
_NOTICE_PERIOD = [
    'select[id*="notice"]',
    'select[name*="notice"]',
    'select[placeholder*="Notice"]',
    '.notice-period select',
]
_COVER_NOTE = [
    'textarea[placeholder*="Cover"]',
    'textarea[id*="cover"]',
    'textarea[name*="cover"]',
    '#coverletter',
]
_SUBMIT_BTN = [
    'button[type="submit"]',
    'button:has-text("Apply Now")',
    'button:has-text("Submit")',
    '.apply-btn-wrap button',
]

# Success signals
_SUCCESS = [
    'div:has-text("Application submitted")',
    '.success-message',
    'div:has-text("Applied Successfully")',
    'span:has-text("Applied")',
]

# Notice period dropdown option mapping (days → option label patterns)
_NOTICE_OPTIONS = {
    0:  ["immediately", "0 days", "immediate"],
    15: ["15 days"],
    30: ["30 days", "1 month", "one month"],
    45: ["45 days"],
    60: ["2 months", "60 days"],
    90: ["3 months", "90 days"],
}


class NaukriQuickApplyHandler(SmartApplyMixin, BaseHandler):
    ats_type = "naukri"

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
            )
            page = await context.new_page()
            try:
                logged_in = await self._ensure_logged_in(page)
                if not logged_in:
                    print("[Naukri] Could not log in — skipping")
                    return False
                return await self._apply_flow(page, job)
            finally:
                await page.close()

    # ── Login (LLM-guided) ────────────────────────────────────────────────────

    async def _ensure_logged_in(self, page: Page) -> bool:
        email    = get_email("naukri")    or ""
        password = get_password("naukri") or ""

        if not email or not password:
            print("[Naukri] No credentials — add via dashboard → Accounts")
            return False

        return await self._smart_login(
            page,
            platform="Naukri",
            home_url=_FEED_CHECK,
            login_url=_LOGIN_URL,
            email=email,
            password=password,
        )

    # ── Apply flow ────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()

        await page.goto(job["link"], wait_until="domcontentloaded")
        await random_delay(2, 4)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Naukri] Already applied: {job.get('title')}")
                return True

        # Click Apply — try fixed selectors first, fall back to smart flow
        clicked = False
        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                clicked = True
                break

        if not clicked:
            print("[Naukri] Fixed selectors missed Apply button — trying smart flow")
            clicked = await self._smart_flow(
                page,
                goal="Find and click the Apply or Quick Apply button for this job. Once clicked and a modal or form appears, respond done. If no apply button exists or job is already applied, respond done.",
                context={"job_title": job.get("title", ""), "company": job.get("company", "")},
                max_steps=6,
            )
            if not clicked:
                print(f"[Naukri] Could not find Apply button: {job.get('link')}")
                return False

        await random_delay(2, 3)

        # Check if modal opened (Quick Apply) or redirected to company site
        modal_visible = False
        for sel in _MODAL:
            if await page.locator(sel).is_visible(timeout=4000):
                modal_visible = True
                break

        if not modal_visible:
            real_url = page.url
            if "naukri" not in real_url.lower():
                print(f"[Naukri] Redirected to external ATS → {real_url}")
                return await self._dispatch(job, real_url)
            print("[Naukri] No Quick Apply modal and not redirected — giving up")
            return False

        print("[Naukri] Quick Apply modal opened")
        return await self._fill_modal(page, job, profile)

    # ── Modal filler ──────────────────────────────────────────────────────────

    async def _fill_modal(self, page: Page, job: dict, profile) -> bool:
        # ── Current Location ──────────────────────────────────────────────────
        for sel in _CURRENT_LOCATION:
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                current_val = await inp.input_value()
                if not current_val.strip() and profile.city:
                    await inp.click(click_count=3)
                    await inp.fill(profile.city)
                    await random_delay(0.5, 1.0)
                    # Dismiss autocomplete dropdown
                    await page.keyboard.press("Escape")
                break

        # ── Current CTC ───────────────────────────────────────────────────────
        for sel in _CURRENT_CTC:
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                current_val = await inp.input_value()
                if not current_val.strip() and profile.current_ctc_lpa:
                    await inp.click(click_count=3)
                    await inp.fill(str(profile.current_ctc_lpa))
                    await random_delay(0.3, 0.8)
                break

        # ── Expected CTC ──────────────────────────────────────────────────────
        for sel in _EXPECTED_CTC:
            inp = page.locator(sel).first
            if await inp.is_visible(timeout=1500):
                current_val = await inp.input_value()
                if not current_val.strip() and profile.expected_ctc_lpa:
                    await inp.click(click_count=3)
                    await inp.fill(str(profile.expected_ctc_lpa))
                    await random_delay(0.3, 0.8)
                break

        # ── Notice Period ─────────────────────────────────────────────────────
        for sel in _NOTICE_PERIOD:
            select_el = page.locator(sel).first
            if await select_el.is_visible(timeout=1500):
                await self._select_notice_period(
                    page, select_el, profile.notice_period_days
                )
                break

        # ── Cover Note ────────────────────────────────────────────────────────
        for sel in _COVER_NOTE:
            textarea = page.locator(sel).first
            if await textarea.is_visible(timeout=1500):
                cover = self._generate_cover_letter(job)
                self._last_cover_letter = cover
                if cover:
                    await textarea.click()
                    await asyncio.sleep(0.3)
                    await textarea.fill(cover[:2000])
                    await random_delay(0.5, 1.0)
                break

        # ── Submit ────────────────────────────────────────────────────────────
        await random_delay(1.0, 2.0)
        submitted = False
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                submitted = True
                break

        if not submitted:
            print("[Naukri] Submit button not found")
            return False

        await random_delay(2, 4)

        # ── Confirm success ───────────────────────────────────────────────────
        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=5000):
                print(f"[Naukri] Applied: {job.get('title')}")
                return True

        # Fallback: check if modal closed (also success signal)
        modal_still_open = False
        for sel in _MODAL:
            if await page.locator(sel).is_visible(timeout=2000):
                modal_still_open = True
                break

        if not modal_still_open:
            print(f"[Naukri] Applied (modal dismissed): {job.get('title')}")
            return True

        print("[Naukri] Submission unclear — modal still visible")
        return False

    # ── ATS dispatch (when Naukri redirects to company site) ─────────────────────

    async def _dispatch(self, job: dict, real_url: str) -> bool:
        from app.apply.ats_detector import detect_ats
        from app.apply.handler_registry import HANDLER_MAP
        from app.apply.queue import mark_skipped

        real_ats = detect_ats(real_url)
        print(f"[Naukri] Real ATS: {real_ats} → {real_url}")

        try:
            from app.db import get_connection
            conn = get_connection()
            try:
                cur = conn.cursor()
                cur.execute(
                    "UPDATE job_applications SET ats_type = %s WHERE job_link = %s",
                    (real_ats, job["link"]),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception as e:
            print(f"[Naukri] DB update failed: {e}")

        handler_path = HANDLER_MAP.get(real_ats)
        if not handler_path:
            mark_skipped(job["link"], f"no_handler_yet:{real_ats}")
            print(f"[Naukri] No handler for '{real_ats}' — marked for later")
            return False

        try:
            module_path, class_name = handler_path.rsplit(".", 1)
            module  = importlib.import_module(module_path)
            handler = getattr(module, class_name)()
            real_job = {**job, "link": real_url, "apply_url": real_url}
            print(f"[Naukri] Dispatching to {class_name}")
            return await handler.run(real_job)
        except (ImportError, AttributeError) as e:
            mark_skipped(job["link"], f"handler_load_error:{real_ats}")
            print(f"[Naukri] Handler load failed ({handler_path}): {e}")
            return False

    async def _select_notice_period(self, page: Page, select_el, notice_days: int):
        """Match notice_days to the closest dropdown option."""
        try:
            options = await select_el.locator("option").all()
            option_map = {}
            for opt in options:
                text  = (await opt.inner_text()).strip().lower()
                value = await opt.get_attribute("value") or ""
                option_map[text] = value

            target_patterns = _NOTICE_OPTIONS.get(
                notice_days,
                [f"{notice_days} days"]
            )
            for label, value in option_map.items():
                if any(p in label for p in target_patterns):
                    await select_el.select_option(value=value)
                    return

            # Fallback: first non-empty option
            for label, value in option_map.items():
                if value and value != "0":
                    await select_el.select_option(value=value)
                    return
        except Exception as e:
            print(f"[Naukri] Notice period select failed: {e}")
