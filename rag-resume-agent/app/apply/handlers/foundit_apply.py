# Foundit (formerly Monster India) is a job portal — not an ATS.
# Most jobs redirect to the company's own ATS when Apply is clicked.
#
# This handler acts as a PORTAL PASSTHROUGH:
#   1. Login to Foundit (persistent profile)
#   2. Navigate to job page
#   3. Click Apply — watch where it goes
#   4. Detect the real ATS from the destination URL
#   5. Dispatch to the correct handler (Workday, Greenhouse, etc.)
#      OR handle Foundit's own native apply form if no redirect
#
# Shine and TimesJobs follow the exact same pattern — see notes at the bottom.
# All personal data from candidate_profile.py (RAG).

import asyncio
import importlib
import os

from playwright.async_api import Page, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.smart_apply_mixin import SmartApplyMixin
from app.apply.ats_detector import detect_ats
from app.apply.candidate_profile import get_candidate_profile
from app.apply.account_store import get_email, get_password
from app.linkedin.browser import random_delay

# ── Profile dir ────────────────────────────────────────────────────────────────
_PROFILE_DIR = "data/foundit_profile"
_HOME_URL    = "https://www.foundit.in"
_LOGIN_URL   = "https://www.foundit.in/user/login"

# ── Handler registry (portal → real handler class path) ───────────────────────
# application_worker.py (Day 13) uses the same map.
# Add ATS handlers here as they are built (Days 16-20).
# Replace the local _HANDLER_MAP dict with a single import:
from app.apply.handler_registry import HANDLER_MAP as _HANDLER_MAP


# ── Selectors ─────────────────────────────────────────────────────────────────

_ALREADY_APPLIED = [
    '.alreadyApplied',
    'button:has-text("Already Applied")',
    'span:has-text("Applied")',
    '[data-automation="already-applied"]',
]

_APPLY_BTN = [
    'button:has-text("Apply")',
    '.applyBtn',
    '[data-automation="apply-button"]',
    'button[class*="apply"]',
    'a.apply-btn',
]

_POPUP_CLOSE = [
    'button[aria-label="Close"]',
    '.modal-close',
    'button:has-text("✕")',
    'button:has-text("×")',
    '.close-button',
]

# Foundit native apply form (rare)
_NATIVE_FORM = [
    '.quickApplyForm',
    '.applyFormContainer',
    '#quick-apply',
    '.apply-form',
]
_COVER_LETTER = [
    'textarea[name="coverLetter"]',
    'textarea[placeholder*="cover"]',
    'textarea[placeholder*="yourself"]',
    '#coverLetter',
]
_SUBMIT_BTN = [
    'button[type="submit"]:has-text("Submit")',
    'button:has-text("Apply Now")',
    'button:has-text("Submit Application")',
]
_SUCCESS = [
    'div:has-text("Application submitted")',
    'div:has-text("Applied Successfully")',
    '.successMessage',
]


class FounditApplyHandler(SmartApplyMixin, BaseHandler):
    ats_type = "foundit"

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
                    print("[Foundit] Could not log in — skipping")
                    return False
                return await self._apply_flow(page, job, context)
            finally:
                await page.close()

    # ── Login (LLM-guided) ────────────────────────────────────────────────────

    async def _ensure_logged_in(self, page: Page) -> bool:
        email    = get_email("foundit")    or ""
        password = get_password("foundit") or ""

        if not email or not password:
            print("[Foundit] No credentials — add via dashboard → Accounts")
            return False

        profile = get_candidate_profile()
        return await self._smart_login(
            page,
            platform="Foundit",
            home_url=_HOME_URL,
            login_url=_LOGIN_URL,
            email=email,
            password=password,
            extra_context={"phone": profile.phone} if profile.phone else None,
        )

    async def _dismiss_popups(self, page: Page):
        for sel in _POPUP_CLOSE:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=800):
                    await btn.click()
                    await asyncio.sleep(0.4)
            except Exception:
                pass

    # ── Apply flow ────────────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict, context) -> bool:
        profile = get_candidate_profile()

        await page.goto(job["link"], wait_until="domcontentloaded")
        await random_delay(2, 4)
        await self._dismiss_popups(page)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Foundit] Already applied: {job.get('title')}")
                return True

        # Record URL before clicking Apply — to detect navigation
        url_before = page.url

        # Watch for new tab AND page navigation simultaneously
        new_tab_ref = None
        clicked     = False

        for sel in _APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=4000):
                async with context.expect_page() as tab_info:
                    await btn.click()
                    try:
                        new_tab_ref = await asyncio.wait_for(tab_info.value, timeout=4)
                    except asyncio.TimeoutError:
                        pass
                clicked = True
                break

        if not clicked:
            print(f"[Foundit] No Apply button: {job.get('link')}")
            return False

        await random_delay(2, 3)

        # ── Case 1: New tab opened ─────────────────────────────────────────────
        if new_tab_ref:
            real_url = new_tab_ref.url
            print(f"[Foundit] Apply opened new tab → {real_url}")
            await new_tab_ref.close()
            return await self._dispatch(job, real_url, profile)

        # ── Case 2: Same-page navigation to company ATS ────────────────────────
        url_after = page.url
        if url_after != url_before and "foundit.in" not in url_after:
            print(f"[Foundit] Redirected to → {url_after}")
            return await self._dispatch(job, url_after, profile)

        # ── Case 3: Foundit native apply form appeared ─────────────────────────
        for sel in _NATIVE_FORM:
            if await page.locator(sel).is_visible(timeout=3000):
                print("[Foundit] Native apply form detected")
                return await self._fill_native_form(page, job, profile)

        # ── Case 4: Redirect happened inside same domain (profile/login page) ──
        if "login" in url_after or "register" in url_after:
            print("[Foundit] Redirected to login — session lost")
            return False

        # ── Fallback: check if page changed to an ATS domain ──────────────────
        print(f"[Foundit] Unclear state after Apply — URL: {url_after}")
        if "foundit.in" not in url_after:
            return await self._dispatch(job, url_after, profile)

        return False

    # ── Dispatch to real ATS handler ──────────────────────────────────────────

    async def _dispatch(self, job: dict, real_url: str, profile) -> bool:
        """
        Detects the real ATS from the destination URL and dispatches
        to the appropriate handler. Updates the DB record with the real ATS type.
        """
        real_ats = detect_ats(real_url)
        print(f"[Foundit] Real ATS detected: {real_ats} → {real_url}")

        # Update the DB record so the worker knows the real ATS
        try:
            from app.db import get_connection
            conn = get_connection()
            try:
                cur = conn.cursor()
                cur.execute(
                    "UPDATE job_applications SET ats_type = %s WHERE job_link = %s",
                    (real_ats, job["link"])
                )
                conn.commit()
            finally:
                conn.close()
        except Exception as e:
            print(f"[Foundit] DB update failed: {e}")

        # Check if we have a handler for this ATS
        handler_path = _HANDLER_MAP.get(real_ats)
        if not handler_path:
            # No handler yet (e.g. workday before Day 16) — mark for later
            from app.apply.queue import mark_skipped
            mark_skipped(job["link"], f"no_handler_yet:{real_ats}")
            print(f"[Foundit] No handler for {real_ats} yet — marked for later")
            return False

        # Dynamically load and run the real handler
        try:
            module_path, class_name = handler_path.rsplit(".", 1)
            module  = importlib.import_module(module_path)
            handler = getattr(module, class_name)()

            # Run against the real ATS URL
            real_job = {**job, "link": real_url, "apply_url": real_url}
            print(f"[Foundit] Dispatching to {class_name}")
            return await handler.run(real_job)

        except (ImportError, AttributeError) as e:
            print(f"[Foundit] Handler load failed ({handler_path}): {e}")
            from app.apply.queue import mark_skipped
            mark_skipped(job["link"], f"handler_load_error:{real_ats}")
            return False

    # ── Foundit native form (fallback) ─────────────────────────────────────────

    async def _fill_native_form(self, page: Page, job: dict, profile) -> bool:
        """
        Handles the rare case where Foundit shows its own application form
        instead of redirecting to an external ATS.
        """
        # Cover letter
        for sel in _COVER_LETTER:
            textarea = page.locator(sel).first
            if await textarea.is_visible(timeout=2000):
                cover = self._generate_cover_letter(job)
                self._last_cover_letter = cover
                if cover:
                    await textarea.fill(cover[:2000])
                    await random_delay(0.5, 1.0)
                break

        # Resume (Foundit uses saved profile resume by default)
        # Upload only if a file input is explicitly shown
        file_input = page.locator('input[type="file"]').first
        if await file_input.is_visible(timeout=2000):
            resume_path = self._get_resume_path()
            if resume_path:
                await file_input.set_input_files(resume_path)
                await asyncio.sleep(1.5)

        # Submit
        await random_delay(1.0, 2.0)
        for sel in _SUBMIT_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await random_delay(2, 4)
                break

        # Confirm
        for sel in _SUCCESS:
            if await page.locator(sel).is_visible(timeout=6000):
                print(f"[Foundit] Submitted: {job.get('title')}")
                return True

        return False
