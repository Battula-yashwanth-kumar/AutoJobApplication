# hirist.tech is a tech-focused Indian job portal — not an ATS.
# Jobs either use hirist's own "Quick Apply" form or redirect to a company ATS.
#
# This handler is a PORTAL PASSTHROUGH (same pattern as foundit_apply.py):
#   1. Login to hirist.tech via persistent browser profile
#   2. Navigate to the job page
#   3. Click Apply / Quick Apply — watch where it goes
#   4. New tab / redirect to external ATS → detect ATS, dispatch to real handler
#   5. Hirist's own Quick Apply form → fill and submit natively
#
# Credentials:  HIRIST_EMAIL / HIRIST_PASSWORD  (env or DB account store)
# Profile data: get_candidate_profile() — RAG knowledge base

import asyncio
import importlib
import os
from typing import Optional

from playwright.async_api import Page, BrowserContext, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.smart_apply_mixin import SmartApplyMixin
from app.apply.ats_detector import detect_ats
from app.apply.candidate_profile import get_candidate_profile
from app.apply.account_store import get_email, get_password
from app.apply.handler_registry import HANDLER_MAP as _HANDLER_MAP
from app.linkedin.browser import random_delay

# ── Persistent browser profile ────────────────────────────────────────────────
_PROFILE_DIR = "data/hirist_profile"
_HOME_URL    = "https://www.hirist.tech"
_LOGIN_URL   = "https://www.hirist.tech/auth/login"

# ── Selectors ─────────────────────────────────────────────────────────────────


_ALREADY_APPLIED = [
    'button:has-text("Already Applied")',
    'span:has-text("Already Applied")',
    '.already-applied', '[class*="alreadyApplied"]',
    'button[disabled]:has-text("Apply")',
]

_APPLY_BTNS = [
    'button:has-text("Quick Apply")',
    'button:has-text("Apply Now")',
    'button:has-text("Apply")',
    'a:has-text("Apply Now")',
    'a:has-text("Apply")',
    '[class*="apply-btn"]', '[class*="applyBtn"]',
    '[data-testid="apply-button"]',
]

_POPUP_CLOSE = [
    'button[aria-label="Close"]', '.modal-close',
    'button:has-text("✕")', 'button:has-text("×")',
    'button:has-text("Skip")', 'button:has-text("No thanks")',
    '.close-btn', '[data-testid="close-modal"]',
]

# Hirist native Quick Apply form selectors
_NATIVE_FORM = [
    '.quick-apply-form', '.quickApplyForm',
    '#quick-apply', '.apply-form-modal',
    '.application-form', '[data-testid="quick-apply-form"]',
]
_COVER_LETTER_INPUTS = [
    'textarea[name="coverLetter"]', 'textarea[placeholder*="cover" i]',
    'textarea[placeholder*="yourself" i]', 'textarea[placeholder*="why" i]',
    '#coverLetter', '.cover-letter-input',
]
_SUBMIT_BTNS = [
    'button[type="submit"]:has-text("Submit")',
    'button:has-text("Submit Application")',
    'button:has-text("Apply Now")',
    'button:has-text("Send Application")',
]
_SUCCESS_SIGNALS = [
    'div:has-text("Application submitted")',
    'div:has-text("Applied Successfully")',
    'div:has-text("successfully applied")',
    '.success-message', '.application-success',
    '[data-testid="success-message"]',
]


class HiristApplyHandler(SmartApplyMixin, BaseHandler):
    ats_type = "hirist"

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
                    print("[Hirist] Could not log in — skipping")
                    return False
                return await self._apply_flow(page, job, context)
            finally:
                await page.close()

    # ── Login (LLM-guided) ────────────────────────────────────────────────────

    async def _ensure_logged_in(self, page: Page) -> bool:
        email    = get_email("hirist")    or ""
        password = get_password("hirist") or ""

        if not email or not password:
            print("[Hirist] No credentials — add via dashboard → Accounts")
            return False

        return await self._smart_login(
            page,
            platform="Hirist",
            home_url=_HOME_URL,
            login_url=_LOGIN_URL,
            email=email,
            password=password,
        )

    async def _dismiss_popups(self, page: Page) -> None:
        for sel in _POPUP_CLOSE:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=500):
                    await btn.click()
                    await asyncio.sleep(0.3)
            except Exception:
                pass

    # ── Main apply flow ───────────────────────────────────────────────────────

    async def _apply_flow(self, page: Page, job: dict, context: BrowserContext) -> bool:
        await page.goto(job["link"], wait_until="domcontentloaded")
        await random_delay(2, 4)
        await self._dismiss_popups(page)

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[Hirist] Already applied: {job.get('title')}")
                return True

        url_before  = page.url
        new_tab_ref = None
        clicked     = False

        for sel in _APPLY_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=4000):
                # Watch for new tab simultaneously
                async with context.expect_page() as tab_info:
                    await btn.click()
                    try:
                        new_tab_ref = await asyncio.wait_for(tab_info.value, timeout=4)
                    except asyncio.TimeoutError:
                        pass
                clicked = True
                print(f"[Hirist] Clicked: {sel}")
                break

        if not clicked:
            print(f"[Hirist] No Apply button found: {job.get('link')}")
            return False

        await random_delay(2, 3)

        # ── Case 1: new tab → external ATS ───────────────────────────────────
        if new_tab_ref:
            real_url = new_tab_ref.url
            print(f"[Hirist] Opened new tab → {real_url}")
            await new_tab_ref.close()
            return await self._dispatch(job, real_url)

        # ── Case 2: same-page redirect to external ATS ────────────────────────
        url_after = page.url
        if url_after != url_before and "hirist" not in url_after.lower():
            print(f"[Hirist] Redirected to → {url_after}")
            return await self._dispatch(job, url_after)

        # ── Case 3: hirist Quick Apply native form ────────────────────────────
        for sel in _NATIVE_FORM:
            if await page.locator(sel).is_visible(timeout=3000):
                print("[Hirist] Native Quick Apply form detected")
                return await self._fill_native_form(page, job)

        # ── Case 4: login wall appeared ───────────────────────────────────────
        if "login" in url_after or "auth" in url_after:
            print("[Hirist] Redirected to login — session expired")
            return False

        # ── Fallback: might have navigated to ATS URL within same tab ─────────
        if "hirist" not in url_after.lower():
            print(f"[Hirist] Fallback dispatch → {url_after}")
            return await self._dispatch(job, url_after)

        print(f"[Hirist] Unclear state — URL: {url_after}")
        return False

    # ── Dispatch to real ATS handler ──────────────────────────────────────────

    async def _dispatch(self, job: dict, real_url: str) -> bool:
        real_ats = detect_ats(real_url)
        print(f"[Hirist] Real ATS: {real_ats} → {real_url}")

        # Persist real ATS type in DB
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
            print(f"[Hirist] DB update failed: {e}")

        handler_path = _HANDLER_MAP.get(real_ats)
        if not handler_path:
            from app.apply.queue import mark_skipped
            mark_skipped(job["link"], f"no_handler_yet:{real_ats}")
            print(f"[Hirist] No handler for '{real_ats}' — marked for later")
            return False

        try:
            module_path, class_name = handler_path.rsplit(".", 1)
            module  = importlib.import_module(module_path)
            handler = getattr(module, class_name)()
            real_job = {**job, "link": real_url, "apply_url": real_url}
            print(f"[Hirist] Dispatching to {class_name}")
            return await handler.run(real_job)
        except (ImportError, AttributeError) as e:
            from app.apply.queue import mark_skipped
            mark_skipped(job["link"], f"handler_load_error:{real_ats}")
            print(f"[Hirist] Handler load failed ({handler_path}): {e}")
            return False

    # ── Hirist native Quick Apply form ────────────────────────────────────────

    async def _fill_native_form(self, page: Page, job: dict) -> bool:
        profile = get_candidate_profile()

        # Cover letter / motivation text
        for sel in _COVER_LETTER_INPUTS:
            ta = page.locator(sel).first
            if await ta.is_visible(timeout=2000):
                cover = self._generate_cover_letter(job)
                self._last_cover_letter = cover
                if cover:
                    await ta.fill(cover[:2000])
                    await random_delay(0.5, 1.0)
                break

        # Resume upload (only if an explicit file input is shown)
        file_input = page.locator('input[type="file"]').first
        if await file_input.is_visible(timeout=1500):
            resume_path = self._get_resume_path()
            if resume_path:
                await file_input.set_input_files(resume_path)
                await random_delay(1.5, 2.5)

        # Experience / notice period (simple text fields if present)
        for placeholder, value in [
            ("notice", str(getattr(profile, "notice_period_days", 30))),
            ("experience", str(getattr(profile, "total_years_exp", 2))),
            ("salary", str(getattr(profile, "expected_ctc_lpa", ""))),
        ]:
            inp = page.locator(f'input[placeholder*="{placeholder}" i]').first
            if await inp.is_visible(timeout=500):
                await inp.fill(value)
                await random_delay(0.2, 0.4)

        # Submit
        await random_delay(1.0, 2.0)
        for sel in _SUBMIT_BTNS:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await random_delay(2, 4)
                break

        # Confirm success
        for sel in _SUCCESS_SIGNALS:
            if await page.locator(sel).is_visible(timeout=6000):
                print(f"[Hirist] Submitted: {job.get('title')}")
                return True

        # Check URL-based success too
        if any(k in page.url.lower() for k in ["success", "thank", "confirm", "submitted"]):
            print(f"[Hirist] Submitted (URL signal): {job.get('title')}")
            return True

        print(f"[Hirist] Submission unclear: {job.get('title')}")
        return False
