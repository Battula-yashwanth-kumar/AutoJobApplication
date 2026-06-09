# base_handler.py
#
# Abstract base for every ATS apply handler.
# Provides shared browser utilities, resume upload, cover letter generation,
# and the run() lifecycle wrapper so each handler only implements apply().

from __future__ import annotations

import asyncio
import os
import random
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from playwright.async_api import Page


class BaseHandler(ABC):
    """
    Subclass this for each ATS platform.
    Only apply() needs to be implemented — run() handles the lifecycle.

    Usage:
        handler = LinkedInEasyApplyHandler()
        success = await handler.run(job_dict)
    """

    ats_type: str = "generic"   # override in each subclass

    # Stored by apply() so run() can forward it to mark_submitted()
    _last_cover_letter: Optional[str] = None

    # ── Shared browser utilities ──────────────────────────────────────────────

    @staticmethod
    async def _random_delay(min_s: float = 1.5, max_s: float = 3.5):
        await asyncio.sleep(random.uniform(min_s, max_s))

    @staticmethod
    async def _fill_field(page: Page, selector: str, text: str):
        """
        Clicks a field and types with human-like random delays between keystrokes.
        Clears any existing value first with triple-click select-all.
        """
        try:
            el = page.locator(selector).first
            await el.click(click_count=3)      # select-all existing text
            await asyncio.sleep(0.3)
            for char in text:
                await page.keyboard.type(char, delay=random.randint(55, 130))
                if random.random() < 0.03:     # occasional pause mid-word
                    await asyncio.sleep(random.uniform(0.15, 0.5))
        except Exception as e:
            print(f"[Handler] _fill_field failed for '{selector}': {e}")

    @staticmethod
    async def _select_option(page: Page, selector: str, value: str):
        """Select a <select> dropdown by visible text or value."""
        try:
            await page.locator(selector).first.select_option(label=value)
        except Exception:
            try:
                await page.locator(selector).first.select_option(value=value)
            except Exception as e:
                print(f"[Handler] _select_option failed for '{selector}': {e}")

    @staticmethod
    async def _check_radio(page: Page, label_text: str):
        """Click a radio/checkbox by its visible label text."""
        try:
            await page.locator(f"label:has-text('{label_text}')").first.click()
        except Exception as e:
            print(f"[Handler] _check_radio failed for '{label_text}': {e}")

    # ── Resume utilities ──────────────────────────────────────────────────────

    @staticmethod
    def _get_resume_path() -> Optional[str]:
        """
        Resume path resolution order:
          1. RESUME_PATH env var  — explicit fixed path (recommended)
          2. temp/ folder         — most recently uploaded file via /upload endpoint
        """
        # 1. Explicit env var — set once in .env, never changes
        env_path = os.getenv("RESUME_PATH", "").strip()
        if env_path and Path(env_path).is_file():
            return str(Path(env_path).resolve())

        # 2. Fallback: scan temp/ for the most recently modified PDF/DOCX
        for ext in ("*.pdf", "*.docx"):
            files = sorted(
                Path("temp").glob(ext),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if files:
                return str(files[0].resolve())

        print("[Handler] No resume found — set RESUME_PATH in .env or upload via /upload")
        return None

    @staticmethod
    async def _upload_resume(page: Page, input_selector: str) -> bool:
        """
        Attaches the most recent resume to a file <input>.
        Returns True on success, False if no resume or selector not found.
        """
        resume_path = BaseHandler._get_resume_path()
        if not resume_path:
            print("[Handler] No resume found in temp/ — skipping upload")
            return False
        try:
            await page.locator(input_selector).set_input_files(resume_path)
            await asyncio.sleep(1.5)
            print(f"[Handler] Resume uploaded: {resume_path}")
            return True
        except Exception as e:
            print(f"[Handler] Resume upload failed: {e}")
            return False

    # ── Cover letter ──────────────────────────────────────────────────────────

    @staticmethod
    def _generate_cover_letter(job: dict) -> str:
        """Generates a tailored cover letter. Caches nothing — called once per job."""
        try:
            from app.apply.cover_letter import generate_cover_letter
            return generate_cover_letter(
                job_title=job.get("title", ""),
                company=job.get("company", ""),
                job_description=job.get("description", ""),
            )
        except Exception as e:
            print(f"[Handler] Cover letter generation failed: {e}")
            return ""

    # ── Notification helper ───────────────────────────────────────────────────

    @staticmethod
    def _notify(job: dict, status: str, detail: str = ""):
        try:
            from app.services.notification_service import create_notification, NotifType
            notif_type = NotifType.JOB_MATCHED if status == "submitted" else NotifType.JOB_MATCHED
            body = f"{'Applied to' if status == 'submitted' else 'Failed:'} {job.get('title')} at {job.get('company')}"
            if detail:
                body += f" — {detail}"
            create_notification(
                type=notif_type,
                body=body,
                metadata={"job_link": job.get("link"), "status": status},
            )
        except Exception:
            pass    # notifications are best-effort

    # ── Abstract interface ────────────────────────────────────────────────────

    @abstractmethod
    async def apply(self, job: dict) -> bool:
        """
        Implement the full ATS apply flow.
        Return True if application was submitted, False otherwise.
        Store cover letter on self._last_cover_letter if generated.
        """
        ...

    # ── Lifecycle wrapper ─────────────────────────────────────────────────────

    async def run(self, job: dict) -> bool:
        """
        Calls apply(), then marks the job submitted or failed.
        Always returns bool — never raises.
        """
        from app.apply.queue import mark_submitted, mark_failed

        print(f"[{self.ats_type.upper()}] Applying to {job.get('title')} @ {job.get('company')}")
        try:
            success = await self.apply(job)
            if success:
                mark_submitted(
                    job["link"],
                    cover_letter=self._last_cover_letter,
                    resume_path=self._get_resume_path(),
                )
                self._notify(job, "submitted")
                print(f"[{self.ats_type.upper()}] Submitted: {job.get('title')}")
                return True
            else:
                mark_failed(job["link"], "apply() returned False — no submit button found")
                print(f"[{self.ats_type.upper()}] Failed (no submit): {job.get('title')}")
                return False
        except Exception as e:
            error_msg = str(e)[:200]
            mark_failed(job["link"], error_msg)
            print(f"[{self.ats_type.upper()}] Exception: {error_msg}")
            return False
