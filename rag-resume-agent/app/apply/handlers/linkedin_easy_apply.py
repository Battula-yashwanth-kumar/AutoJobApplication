# linkedin_easy_apply.py
#
# Multi-stage LinkedIn Easy Apply handler.
# Handles every form element type LinkedIn puts in Stage 1 and 2+:
#   - Resume selection (existing cards) OR fresh upload
#   - Yes/No radios answered by question semantics, not blindly
#   - Number inputs: experience years, CTC, notice period
#   - Dropdowns: notice period, education, proficiency
#   - Textareas: cover letter, additional info
#   - Skill proficiency radio groups
#
# Day 21 (question_answerer.py) will replace _smart_answer() with LLM calls
# for questions that fall through the keyword classifier here.

import asyncio
import os
import random
import re
from typing import Optional

from playwright.async_api import Page, Locator, async_playwright

from app.apply.base_handler import BaseHandler
from app.apply.candidate_profile import get_candidate_profile
from app.apply.captcha_solver import detect_and_solve as _solve_captcha
from app.linkedin.browser import get_browser_context, ensure_logged_in, random_delay
from app.apply.question_answerer import answer_question_llm


# ── Selectors ─────────────────────────────────────────────────────────────────

_EASY_APPLY_BTN = [
    'button[aria-label*="Easy Apply"]',
    'button.jobs-apply-button:has-text("Easy Apply")',
    '.jobs-s-apply button:has-text("Easy Apply")',
    'button:has-text("Easy Apply")',            # broadest fallback — catches any UI change
    '.jobs-apply-button:has-text("Easy Apply")',
]
_MODAL            = '.jobs-easy-apply-modal'
_NEXT_BTN         = [
    'button[aria-label="Continue to next step"]',
    'button[aria-label*="next step"]',
    'footer button.artdeco-button--primary',
]
_REVIEW_BTN       = 'button[aria-label*="Review"]'
_SUBMIT_BTN       = 'button[aria-label="Submit application"]'

_RESUME_CARD      = '.jobs-document-upload-redesign-card__container'
_RESUME_CARD_RADIO = '.jobs-document-upload-redesign-card input[type="radio"]'
_RESUME_CARD_TITLE = '.jobs-document-upload-redesign-card__resume-title'
_UPLOAD_BTN        = [
    'button:has-text("Upload a different resume")',
    'button:has-text("Change resume")',
    'label:has-text("Upload resume")',
]
_FILE_INPUT        = 'input[type="file"]'

_COVER_LETTER_BOX = [
    'textarea[name="coverLetter"]',
    '.jobs-easy-apply-form-section__textarea',
    'div[data-test-text-editor] .ql-editor',
]

# A form "section" — each question lives in one of these
_FORM_SECTION     = '.jobs-easy-apply-form-section__group-fields, .fb-form-element'
# Label inside a section
_SECTION_LABEL    = 'label, legend, .fb-form-element-label__title, .artdeco-text-input--label'

_ALREADY_APPLIED  = [
    'button[aria-label*="Applied"]',
    '.jobs-apply-button:has-text("Applied")',
]


# ── Candidate Context (from env — set once in .env) ──────────────────────────
# These are personal defaults. The LLM question answerer in Day 21 will make
# these smarter by reading the RAG profile instead.

def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()

_CANDIDATE = {
    "phone":          _env("PHONE_NUMBER"),
    "city":           _env("JOB_LOCATION", "Bangalore"),
    "notice_days":    _env("NOTICE_PERIOD_DAYS", "0"),      # 0 = immediate joiner
    "current_ctc":    _env("CURRENT_CTC_LPA", "0"),
    "expected_ctc":   _env("EXPECTED_CTC_LPA", "0"),
    "total_exp":      _env("TOTAL_EXPERIENCE_YEARS", "2"),
    "education":      _env("HIGHEST_EDUCATION", "Bachelor's"),
    "authorized_in":  _env("WORK_AUTHORIZED_COUNTRIES", "india").lower(),
    "needs_visa":     _env("NEEDS_VISA_SPONSORSHIP", "no").lower(),
    "willing_relocate": _env("WILLING_TO_RELOCATE", "yes").lower(),
    "preferred_mode": _env("WORK_MODE_PREFERENCE", "remote"),    # remote/hybrid/onsite
    "gender":         _env("GENDER", ""),                        # leave blank = skip
    "nationality":    _env("NATIONALITY", "Indian"),
}

# Notice period dropdown option mapping (label → value in LPA/days)
_NOTICE_MAP = {
    "0":   ["immediate", "0 days", "0"],
    "15":  ["15 days", "15"],
    "30":  ["30 days", "1 month", "one month", "30"],
    "45":  ["45 days", "45"],
    "60":  ["2 months", "60 days", "60"],
    "90":  ["3 months", "90 days", "90"],
}

_EDUCATION_MAP = {
    "Bachelor's": ["bachelor", "b.e", "b.tech", "be ", "btech", "ug", "undergraduate"],
    "Master's":   ["master", "m.e", "m.tech", "mtech", "pg", "postgraduate", "mba"],
    "PhD":        ["phd", "doctorate"],
    "Diploma":    ["diploma"],
    "High School":["high school", "12th", "10+2"],
}

_PROFICIENCY_MAP = {
    # If the candidate lists the skill → Proficient/Advanced; else Intermediate
    "beginner":      ["beginner", "basic", "novice", "entry"],
    "intermediate":  ["intermediate", "mid", "moderate"],
    "proficient":    ["proficient", "advanced", "expert", "senior"],
    "native":        ["native", "fluent"],
}


# ── Question Classifier ───────────────────────────────────────────────────────

class _QuestionType:
    NOTICE_PERIOD   = "notice_period"
    EXPERIENCE_YEARS= "experience_years"
    CURRENT_CTC     = "current_ctc"
    EXPECTED_CTC    = "expected_ctc"
    WORK_AUTH       = "work_auth"
    VISA_SPONSOR    = "visa_sponsorship"
    RELOCATE        = "relocate"
    REMOTE          = "remote_ok"
    ONSITE          = "onsite_ok"
    EDUCATION       = "education"
    PROFICIENCY     = "proficiency"
    PHONE           = "phone"
    CITY            = "city"
    GENDER          = "gender"
    DISABILITY      = "disability"
    VETERAN         = "veteran"
    COVER_LETTER    = "cover_letter"
    CURRENTLY_NOTICE= "currently_in_notice"
    UNKNOWN         = "unknown"


_CLASSIFY_RULES: list[tuple[str, str]] = [
    # (regex pattern on lowercased label, QuestionType)
    (r"notice\s*period",                      _QuestionType.NOTICE_PERIOD),
    (r"currently\s+(serving|in)\s+notice",    _QuestionType.CURRENTLY_NOTICE),
    (r"(years?|yrs?).*(experience|exp)\b",    _QuestionType.EXPERIENCE_YEARS),
    (r"(experience|exp).*(years?|yrs?)\b",    _QuestionType.EXPERIENCE_YEARS),
    (r"current\s*(ctc|salary|compensation)",  _QuestionType.CURRENT_CTC),
    (r"expected\s*(ctc|salary|compensation)", _QuestionType.EXPECTED_CTC),
    (r"(authorized|eligible|right).*(work|employment)", _QuestionType.WORK_AUTH),
    (r"work.*(authorized|authorization|authorised)", _QuestionType.WORK_AUTH),
    (r"(visa|sponsorship|work\s*permit)",     _QuestionType.VISA_SPONSOR),
    (r"relocat",                              _QuestionType.RELOCATE),
    (r"\bremote\b",                           _QuestionType.REMOTE),
    (r"(onsite|on.?site|office|hybrid)",      _QuestionType.ONSITE),
    (r"(education|degree|qualification|bachelor|master|phd)", _QuestionType.EDUCATION),
    (r"(proficien|proficiency|fluency|level|skill level)", _QuestionType.PROFICIENCY),
    (r"\bphone\b",                            _QuestionType.PHONE),
    (r"\bcity\b|\blocation\b",               _QuestionType.CITY),
    (r"\bgender\b",                           _QuestionType.GENDER),
    (r"(disability|disabled)",               _QuestionType.DISABILITY),
    (r"veteran",                              _QuestionType.VETERAN),
    (r"cover\s*letter",                       _QuestionType.COVER_LETTER),
]

_CLASSIFY_RE = [(re.compile(p, re.I), q) for p, q in _CLASSIFY_RULES]


def _classify(label_text: str) -> str:
    for pat, q_type in _CLASSIFY_RE:
        if pat.search(label_text):
            return q_type
    return _QuestionType.UNKNOWN


def _smart_answer(q_type: str, label_text: str) -> Optional[str]:
    """
    Answers form questions using the live candidate profile from RAG.
    Returns None to skip sensitive fields (gender, disability, veteran).
    Day 21 (question_answerer.py) extends this for UNKNOWN question types via LLM.
    """
    p = get_candidate_profile()   # cached after first call — free on subsequent calls

    if q_type == _QuestionType.NOTICE_PERIOD:
        return str(p.notice_period_days)

    if q_type == _QuestionType.CURRENTLY_NOTICE:
        return "Yes" if p.currently_serving_notice else "No"

    if q_type == _QuestionType.EXPERIENCE_YEARS:
        return str(int(p.total_experience_years))

    if q_type == _QuestionType.CURRENT_CTC:
        return str(p.current_ctc_lpa)

    if q_type == _QuestionType.EXPECTED_CTC:
        return str(p.expected_ctc_lpa)

    if q_type == _QuestionType.WORK_AUTH:
        country_in_label = _extract_country(label_text)
        if country_in_label and country_in_label not in p.work_authorized_countries:
            return "No"
        return "Yes"

    if q_type == _QuestionType.VISA_SPONSOR:
        return "Yes" if p.needs_visa_sponsorship else "No"

    if q_type == _QuestionType.RELOCATE:
        return "Yes" if p.willing_to_relocate else "No"

    if q_type == _QuestionType.REMOTE:
        return "Yes"

    if q_type == _QuestionType.ONSITE:
        return "Yes" if p.work_mode_preference in ("onsite", "hybrid") else "No"

    if q_type == _QuestionType.EDUCATION:
        return p.highest_education

    if q_type == _QuestionType.PHONE:
        return p.phone

    if q_type == _QuestionType.CITY:
        return p.city

    if q_type == _QuestionType.PROFICIENCY:
        # Extract skill name from label e.g. "Rate your Java proficiency"
        skill = _extract_skill_from_label(label_text, p.skills)
        return "Proficient" if skill else "Intermediate"

    # Skip sensitive fields — leave at LinkedIn default
    if q_type in (_QuestionType.GENDER, _QuestionType.DISABILITY, _QuestionType.VETERAN):
        return None

    return None  # UNKNOWN — Day 21 LLM will handle


def _extract_skill_from_label(label_text: str, candidate_skills: list[str]) -> Optional[str]:
    """Returns the matching skill if the question names a skill the candidate has."""
    lower = label_text.lower()
    for skill in candidate_skills:
        if skill in lower:
            return skill
    return None


def _extract_country(text: str) -> str:
    """Crude country extractor from a question label."""
    countries = {
        "india": "india", "us": "us", "usa": "us", "united states": "us",
        "uk": "uk", "united kingdom": "uk", "canada": "canada",
        "australia": "australia", "singapore": "singapore",
    }
    lower = text.lower()
    for name, code in countries.items():
        if name in lower:
            return code
    return ""


# ── Handler Class ─────────────────────────────────────────────────────────────

class LinkedInEasyApplyHandler(BaseHandler):
    ats_type = "linkedin"

    _is_manual_apply: bool = False   # set True when no Easy Apply button found

    async def apply(self, job: dict) -> bool:
        self._is_manual_apply = False
        async with async_playwright() as pw:
            context = await get_browser_context(pw)
            page    = await ensure_logged_in(context)
            try:
                return await self._easy_apply_flow(page, job)
            finally:
                await page.close()

    async def run(self, job: dict) -> bool:
        """Overrides BaseHandler.run() to handle manual-apply case gracefully."""
        from app.apply.queue import mark_submitted, mark_failed, mark_skipped

        print(f"[LINKEDIN] Applying to {job.get('title')} @ {job.get('company')}")
        try:
            success = await self.apply(job)
            if success:
                mark_submitted(
                    job["link"],
                    cover_letter=self._last_cover_letter,
                    resume_path=self._get_resume_path(),
                )
                self._notify(job, "submitted")
                print(f"[LINKEDIN] Submitted: {job.get('title')}")
                return True
            elif self._is_manual_apply:
                mark_skipped(job["link"], "No Easy Apply — external application required")
                print(f"[LINKEDIN] Skipped (manual apply needed): {job.get('title')}")
                return False
            else:
                mark_failed(job["link"], "apply() returned False — no submit button found")
                print(f"[LINKEDIN] Failed (no submit): {job.get('title')}")
                return False
        except Exception as e:
            error_msg = str(e)[:200]
            mark_failed(job["link"], error_msg)
            print(f"[LINKEDIN] Exception: {error_msg}")
            return False

    # ── Main flow ──────────────────────────────────────────────────────────────

    # Labels set by _easy_apply_flow so the worker knows what happened
    _is_expired:     bool = False
    _external_ats:   str  = ""      # e.g. "workday", "greenhouse"
    _external_url:   str  = ""

    async def _easy_apply_flow(self, page: Page, job: dict) -> bool:
        self._is_expired   = False
        self._external_ats = ""
        self._external_url = ""

        await page.goto(job["link"], wait_until="domcontentloaded")
        await random_delay(2, 4)

        # ── Detect expired/closed job ──────────────────────────────────────────
        # If the page has no job-related content after load, the posting is gone.
        job_content_sel = [
            '.jobs-unified-top-card',
            '.job-view-layout',
            '.jobs-details',
            'h1.job-details-jobs-unified-top-card__job-title',
            '.jobs-apply-button',
            'button:has-text("Apply")',
            'button:has-text("Easy Apply")',
        ]
        content_found = False
        for sel in job_content_sel:
            try:
                if await page.locator(sel).first.is_visible(timeout=3000):
                    content_found = True
                    break
            except Exception:
                pass

        if not content_found:
            print(f"[LinkedIn] Job page has no content — posting expired: {job.get('title')}")
            self._is_expired = True
            return False

        # Already applied?
        for sel in _ALREADY_APPLIED:
            if await page.locator(sel).is_visible(timeout=2000):
                print(f"[LinkedIn] Already applied: {job.get('title')}")
                return True

        # ── Try Easy Apply ─────────────────────────────────────────────────────
        clicked = False
        for sel in _EASY_APPLY_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                clicked = True
                break

        if not clicked:
            # ── Try regular Apply → detect external ATS ────────────────────────
            print(f"[LinkedIn] No Easy Apply — trying regular Apply button")
            dispatched = await self._try_external_apply(page, job)
            if not dispatched:
                self._is_manual_apply = True
            return False   # always False here; ATS worker will handle later

        await random_delay(2, 3)

        # Wait for modal
        modal = page.locator(_MODAL)
        try:
            await modal.wait_for(state="visible", timeout=10000)
        except Exception:
            print("[LinkedIn] Modal did not open")
            return False

        cover_letter = self._generate_cover_letter(job)
        self._last_cover_letter = cover_letter

        # Step through wizard (max 15 steps)
        for step_num in range(15):
            await random_delay(1.0, 2.5)
            await _solve_captcha(page)   # no-op when no CAPTCHA is present

            print(f"[LinkedIn] Processing step {step_num + 1}")
            await self._fill_all_sections(page, job, cover_letter)

            # Submit on final step
            submit = page.locator(_SUBMIT_BTN)
            if await submit.is_visible(timeout=2000):
                await random_delay(1.0, 2.0)
                await submit.click()
                await random_delay(2, 4)
                if not await modal.is_visible(timeout=5000):
                    print(f"[LinkedIn] Submitted: {job.get('title')}")
                    return True
                continue

            # Review before submit
            review = page.locator(_REVIEW_BTN)
            if await review.is_visible(timeout=2000):
                await review.click()
                await random_delay(1, 2)
                continue

            # Next step
            moved = False
            for sel in _NEXT_BTN:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    moved = True
                    break

            if not moved:
                print(f"[LinkedIn] Stuck on step {step_num + 1}")
                break

        return False

    # ── External Apply: click Apply, detect redirect ATS ──────────────────────

    async def _try_external_apply(self, page: Page, job: dict) -> bool:
        """
        When there is no Easy Apply button, click the regular 'Apply' button,
        detect the ATS from the redirect URL, and update the DB so the ATS
        worker can pick it up next time.
        Returns True if ATS was detected and DB was updated.
        """
        from app.apply.ats_detector import detect_ats

        _APPLY_BTN_EXTERNAL = [
            'button:has-text("Apply"):visible',
            '.jobs-apply-button:visible',
            'a:has-text("Apply on company website"):visible',
        ]

        btn_loc = None
        for sel in _APPLY_BTN_EXTERNAL:
            try:
                loc = page.locator(sel).first
                if await loc.is_visible(timeout=2000):
                    btn_loc = loc
                    break
            except Exception:
                pass

        if btn_loc is None:
            print(f"[LinkedIn] No Apply button either — likely expired")
            self._is_expired = True
            return False

        url_before = page.url
        real_url   = ""

        try:
            async with page.context.expect_page() as new_tab_info:
                await btn_loc.click()
                try:
                    new_tab  = await asyncio.wait_for(new_tab_info.value, timeout=5)
                    real_url = new_tab.url
                    await new_tab.close()
                except asyncio.TimeoutError:
                    pass
        except Exception:
            pass

        if not real_url:
            await asyncio.sleep(3)
            url_after = page.url
            if url_after != url_before and "linkedin" not in url_after:
                real_url = url_after

        if not real_url or "linkedin" in real_url:
            print(f"[LinkedIn] Could not detect external ATS URL")
            return False

        ats = detect_ats(real_url)
        print(f"[LinkedIn] External ATS detected: {ats} → {real_url[:80]}")
        self._external_ats = ats
        self._external_url = real_url

        # Update ats_type in DB so the right platform worker picks it up
        try:
            from app.db import get_connection
            conn = get_connection()
            try:
                cur = conn.cursor()
                cur.execute(
                    "UPDATE job_applications SET ats_type = %s, status = 'queued', "
                    "updated_at = NOW() WHERE job_link = %s",
                    (ats, job["link"])
                )
                conn.commit()
                print(f"[LinkedIn] Re-queued as ats_type={ats}")
            finally:
                conn.close()
        except Exception as e:
            print(f"[LinkedIn] DB update failed: {e}")

        return True

    # ── Stage filler — called once per modal page ──────────────────────────────

    async def _fill_all_sections(self, page: Page, job: dict, cover_letter: str):
        """
        Scans the current modal page for all form elements and fills each one.
        Runs resume handling first (Stage 1), then all question sections (Stage 2+).
        """
        # Resume section (Stage 1 primary, but can appear on any step)
        await self._handle_resume_section(page)

        # Cover letter textarea (may appear on any step)
        for sel in _COVER_LETTER_BOX:
            box = page.locator(sel).first
            if await box.is_visible(timeout=1000):
                if cover_letter:
                    await self._paste_cover_letter(page, box, cover_letter)
                break

        # Scan all question sections on the current page
        sections = await page.locator(
            '.jobs-easy-apply-form-section__group-fields, '
            '.fb-form-element, '
            '.jobs-easy-apply-form-section'
        ).all()

        for section in sections:
            await self._handle_section(section)

    async def _handle_section(self, section: Locator):
        """
        Reads the label for a section, classifies the question, and fills
        the appropriate input type (text, number, select, radio).
        """
        # Get the human-readable question label
        label_text = ""
        for sel in (_SECTION_LABEL,):
            el = section.locator(sel).first
            if await el.is_visible(timeout=500):
                label_text = (await el.inner_text()).strip()
                break

        if not label_text:
            return

        q_type = _classify(label_text)
        answer = _smart_answer(q_type, label_text)

        print(f"[LinkedIn] Section: '{label_text[:60]}' → type={q_type}, answer={answer}")

        if answer is None:
            return  # intentional skip (gender, disability)
        if answer == "":
            # Regex didn't classify — try LLM fallback
            answer = await answer_question_llm(label_text, q_type or "text", None, {}, None)
            if not answer:
                return

        # ── Detect the input type inside this section ──────────────────────
        # 1. <select> dropdown
        select_el = section.locator("select").first
        if await select_el.is_visible(timeout=500):
            await self._fill_select(select_el, q_type, answer)
            return

        # 2. Radio group (Yes/No or proficiency)
        radios = await section.locator('input[type="radio"]').all()
        if radios:
            await self._fill_radio_group(section, radios, q_type, answer, label_text)
            return

        # 3. Checkbox group
        checkboxes = await section.locator('input[type="checkbox"]').all()
        if checkboxes and q_type != _QuestionType.UNKNOWN:
            await self._fill_checkbox_group(section, checkboxes, answer)
            return

        # 4. Number input
        num_input = section.locator('input[type="number"]').first
        if await num_input.is_visible(timeout=500):
            await num_input.click(click_count=3)
            await num_input.fill(str(answer))
            return

        # 5. Text input
        text_input = section.locator('input[type="text"], input:not([type])').first
        if await text_input.is_visible(timeout=500):
            current = await text_input.input_value()
            if not current.strip():  # don't overwrite pre-filled data
                await text_input.click(click_count=3)
                await text_input.fill(str(answer))
            return

        # 6. Textarea (not cover letter — already handled above)
        textarea = section.locator("textarea").first
        if await textarea.is_visible(timeout=500) and q_type != _QuestionType.COVER_LETTER:
            if q_type != _QuestionType.UNKNOWN:
                await textarea.fill(str(answer))

    # ── Specific field fillers ─────────────────────────────────────────────────

    async def _fill_select(self, select_el: Locator, q_type: str, answer: str):
        """
        Fills a <select> dropdown.
        For notice period: tries to match the days value to the closest option.
        For education: matches the degree string.
        """
        try:
            options = await select_el.locator("option").all()
            option_texts = []
            for opt in options:
                text = (await opt.inner_text()).strip().lower()
                option_texts.append(text)

            if q_type == _QuestionType.NOTICE_PERIOD:
                target_days = answer  # e.g. "30"
                candidates  = _NOTICE_MAP.get(target_days, [answer.lower()])
                for opt_text in option_texts:
                    if any(c in opt_text for c in candidates):
                        await select_el.select_option(label=opt_text)
                        return
                # Fallback: select first non-empty option
                await select_el.select_option(index=1)

            elif q_type == _QuestionType.EDUCATION:
                for deg, synonyms in _EDUCATION_MAP.items():
                    if any(syn in answer.lower() for syn in synonyms):
                        for opt_text in option_texts:
                            if any(syn in opt_text for syn in synonyms):
                                await select_el.select_option(label=opt_text)
                                return

            else:
                # Generic: try direct value/label match
                try:
                    await select_el.select_option(label=answer)
                except Exception:
                    await select_el.select_option(value=answer)

        except Exception as e:
            print(f"[LinkedIn] select fill failed: {e}")

    async def _fill_radio_group(
        self, section: Locator, radios: list, q_type: str, answer: str, label_text: str
    ):
        """
        Clicks the correct radio in a group.
        Handles Yes/No binary radios and multi-option proficiency radios.
        """
        try:
            # Build label→radio map
            radio_labels = {}
            for radio in radios:
                radio_id = await radio.get_attribute("id") or ""
                if radio_id:
                    lbl = section.locator(f'label[for="{radio_id}"]').first
                    if await lbl.is_visible(timeout=300):
                        text = (await lbl.inner_text()).strip().lower()
                        radio_labels[text] = radio

            if not radio_labels:
                # Fallback: try clicking label by text
                target = page_locator = section.locator(
                    f'label:has-text("{answer}")'
                ).first
                if await target.is_visible(timeout=500):
                    await target.click()
                return

            # Match answer to closest radio label
            answer_lower = answer.lower()
            for label_text_opt, radio in radio_labels.items():
                if answer_lower in label_text_opt or label_text_opt in answer_lower:
                    if not await radio.is_checked():
                        await radio.click()
                        await asyncio.sleep(0.3)
                    return

            # No match — for Yes/No, default to "yes"
            for label_text_opt, radio in radio_labels.items():
                if "yes" in label_text_opt:
                    if not await radio.is_checked():
                        await radio.click()
                    return

        except Exception as e:
            print(f"[LinkedIn] radio fill failed: {e}")

    async def _fill_checkbox_group(self, section: Locator, checkboxes: list, answer: str):
        """Checks the checkbox whose label matches the answer."""
        try:
            target = section.locator(f'label:has-text("{answer}")').first
            if await target.is_visible(timeout=500):
                await target.click()
        except Exception as e:
            print(f"[LinkedIn] checkbox fill failed: {e}")

    async def _paste_cover_letter(self, page: Page, box: Locator, cover_letter: str):
        """Types the cover letter into a textarea with human-like pacing."""
        try:
            await box.click()
            await asyncio.sleep(0.3)
            await page.keyboard.press("Control+a")
            await page.keyboard.type(
                cover_letter[:2000],
                delay=random.randint(15, 40),
            )
        except Exception as e:
            print(f"[LinkedIn] Cover letter paste failed: {e}")

    # ── Resume section (Stage 1) ───────────────────────────────────────────────

    async def _handle_resume_section(self, page: Page) -> None:
        """
        State 1 — Existing resume cards: select the first (most recent) one.
        State 2 — No prior uploads: click upload button → attach file from temp/.
        """
        card = page.locator(_RESUME_CARD).first
        if await card.is_visible(timeout=2000):
            radios = await page.locator(_RESUME_CARD_RADIO).all()
            if radios:
                first = radios[0]
                if await first.is_checked():
                    title = await page.locator(_RESUME_CARD_TITLE).first.inner_text()
                    print(f"[LinkedIn] Resume pre-selected: {title.strip()}")
                    return
                await first.click()
                await asyncio.sleep(0.5)
                title = await page.locator(_RESUME_CARD_TITLE).first.inner_text()
                print(f"[LinkedIn] Selected resume: {title.strip()}")
            return

        # No existing cards — upload from disk
        resume_path = self._get_resume_path()
        if not resume_path:
            print("[LinkedIn] No resume in temp/ — skipping")
            return

        for sel in _UPLOAD_BTN:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                await btn.click()
                await asyncio.sleep(1.5)
                break

        try:
            await page.locator(_FILE_INPUT).set_input_files(resume_path, timeout=5000)
            await asyncio.sleep(2.0)
            print(f"[LinkedIn] Uploaded resume: {resume_path}")
        except Exception as e:
            print(f"[LinkedIn] Resume upload failed: {e}")
