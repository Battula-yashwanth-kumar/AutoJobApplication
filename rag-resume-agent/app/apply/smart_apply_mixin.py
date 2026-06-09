# LLM-guided browser automation mixin.
#
# Replaces brittle fixed CSS selectors with an LLM-in-the-loop approach:
#   1. Snapshot all visible interactive elements on the page
#   2. Inject data-smart-idx attributes (reliable DOM targeting)
#   3. Ask LLM: "given this page state + goal + history, what is the next action?"
#   4. Execute the LLM-chosen action via Playwright
#   5. Repeat until done / failed / max_steps
#
# Usage:
#   class MyHandler(SmartApplyMixin, BaseHandler):
#       async def apply(self, job):
#           ...
#           await self._smart_login(page, "Foundit", HOME, LOGIN, email, pwd)
#           return await self._smart_flow(page, goal="apply for job", context={...})

import asyncio
import json
import re

from playwright.async_api import Page

# JS that collects visible interactive elements and injects data-smart-idx attrs.
_PAGE_STATE_JS = r"""() => {
    document.querySelectorAll('[data-smart-idx]').forEach(
        el => el.removeAttribute('data-smart-idx')
    );

    const elements = [];
    let idx = 0;
    const seen = new WeakSet();

    const SELECTORS = [
        'button:not([disabled])',
        'input:not([type="hidden"]):not([disabled])',
        'select:not([disabled])',
        'textarea:not([disabled])',
        'a[href]',
        '[role="button"]:not([disabled])',
        '[role="combobox"]',
        '[role="checkbox"]',
        '[role="radio"]',
        '[role="tab"]',
        '[role="menuitem"]',
    ];

    for (const sel of SELECTORS) {
        let els;
        try { els = document.querySelectorAll(sel); } catch { continue; }
        for (const el of els) {
            if (seen.has(el)) continue;
            seen.add(el);

            const rect = el.getBoundingClientRect();
            if (!rect.width || !rect.height) continue;
            if (rect.top < -100 || rect.top > window.innerHeight + 400) continue;

            const cs = window.getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) continue;

            el.setAttribute('data-smart-idx', String(idx));

            const tag  = el.tagName.toLowerCase();
            const type = el.getAttribute('type') || '';
            const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120);
            const ph   = el.getAttribute('placeholder') || '';
            const name = el.getAttribute('name') || '';
            const id   = el.getAttribute('id') || '';
            const aria = el.getAttribute('aria-label') || '';
            const val  = (el.value || el.getAttribute('value') || '').slice(0, 60);

            let label = '';
            if (id) {
                try {
                    const lbl = document.querySelector('label[for="' + CSS.escape(id) + '"]');
                    if (lbl) label = (lbl.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80);
                } catch {}
            }

            let options = [];
            if (tag === 'select') {
                options = Array.from(el.options).map(o => o.text.trim()).filter(Boolean).slice(0, 12);
            }

            elements.push({ idx, tag: type ? tag+'['+type+']' : tag,
                text: text || ph || aria || label || name || '',
                label, placeholder: ph, name, id, value: val, options });
            idx++;
        }
    }

    // Key visible text (headings, error/success messages, labels)
    const keyText = [];
    const seenTxt = new Set();
    const TEXT_SELS = 'h1,h2,h3,h4,[class*="error"],[class*="Error"],[class*="success"],[class*="Success"],[role="alert"],[class*="alert"],[class*="message"],[class*="Message"]';
    try {
        for (const el of document.querySelectorAll(TEXT_SELS)) {
            const r = el.getBoundingClientRect();
            if (!r.width || r.top < 0 || r.top > window.innerHeight) continue;
            const t = (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 200);
            if (t.length > 2 && !seenTxt.has(t)) { keyText.push(t); seenTxt.add(t); }
            if (keyText.length >= 20) break;
        }
    } catch {}

    return { url: window.location.href, title: document.title.slice(0, 100), elements, key_text: keyText };
}"""


def _call_llm_sync(prompt: str) -> str:
    """Synchronous LLM call using the project's configured model (Vertex AI / Gemini)."""
    from app.rag.model import get_llm
    llm = get_llm()
    result = llm.invoke(prompt)
    # LangChain returns an AIMessage; extract text
    if hasattr(result, "content"):
        return result.content
    return str(result)


class SmartApplyMixin:
    """Mixin that adds LLM-guided browser automation to any BaseHandler subclass."""

    # ── Page state ─────────────────────────────────────────────────────────────

    async def _get_page_state(self, page: Page) -> tuple[dict, list[dict]]:
        """Snapshot visible elements; inject data-smart-idx. Returns (state, elements)."""
        try:
            state = await page.evaluate(_PAGE_STATE_JS)
            return state, state.get("elements", [])
        except Exception as e:
            fallback = {"url": page.url, "title": "", "elements": [], "key_text": [], "error": str(e)}
            return fallback, []

    # ── LLM decision ───────────────────────────────────────────────────────────

    async def _llm_next_action(
        self,
        state: dict,
        goal: str,
        history: list[dict],
        context: dict,
    ) -> dict:
        """Ask LLM for the single next browser action."""
        elements = state.get("elements", [])

        elem_lines = []
        for e in elements[:50]:
            line = f"  [{e['idx']}] {e['tag']}: \"{e['text'][:80]}\""
            if e.get("label") and e["label"] not in e.get("text", ""):
                line += f" | label: \"{e['label'][:50]}\""
            if e.get("placeholder") and e["placeholder"] not in e.get("text", ""):
                line += f" | hint: \"{e['placeholder'][:50]}\""
            if e.get("value"):
                line += f" | filled: \"{e['value'][:30]}\""
            if e.get("options"):
                line += f" | opts: {e['options'][:6]}"
            elem_lines.append(line)

        hist_lines = [
            f"  {i+1}. {h['action']} [{h.get('element_idx','')}]"
            f" \"{h.get('element_text','')[:40]}\" -> \"{h.get('value','')[:25]}\""
            f" => {h.get('result','')[:50]}"
            for i, h in enumerate(history[-8:])
        ]

        ctx_lines = [f"  {k}: {v}" for k, v in (context or {}).items() if v]

        prompt = (
            f"You control a browser. Goal: {goal}\n\n"
            f"URL: {state.get('url','')}\n"
            f"Title: {state.get('title','')}\n\n"
            "Key page text:\n"
            + ("\n".join(f"  - {t}" for t in state.get("key_text", [])) or "  (none)")
            + "\n\nInteractive elements:\n"
            + ("\n".join(elem_lines) or "  (none)")
            + ("\n\nHistory:\n" + "\n".join(hist_lines) if hist_lines else "")
            + ("\n\nContext:\n" + "\n".join(ctx_lines) if ctx_lines else "")
            + """

Pick the SINGLE next action. Reply with JSON only:
{"action":"click|fill|select|wait|scroll|read_otp|done|failed","element_index":N,"value":"...","reason":"..."}

Rules:
- done: goal fully achieved (logged in, application submitted, already applied)
- failed: truly unrecoverable (no apply button anywhere, permanent access denied)
- "Already Applied" / applied badge visible → done
- fill: type exact value into input at element_index
- select: pick option by visible text
- read_otp: page shows OTP/verification code input — set element_index to that input (we will auto-read from email)
- CAPTCHA: do NOT use failed for CAPTCHA — it is solved automatically; use wait instead
- Don't repeat a failed action from history
- Prefer the most specific, visible element
JSON only:"""
        )

        try:
            raw = await asyncio.to_thread(_call_llm_sync, prompt)
            raw = raw.strip()
            # Strip markdown fences if present
            raw = re.sub(r'^```(?:json)?\s*', '', raw, flags=re.MULTILINE)
            raw = re.sub(r'\s*```\s*$', '', raw, flags=re.MULTILINE)
            # Extract outermost JSON object
            start = raw.find('{')
            end   = raw.rfind('}')
            if start != -1 and end > start:
                return json.loads(raw[start:end + 1])
        except Exception as e:
            print(f"[SmartApply] LLM error: {e}")

        return {"action": "failed", "reason": "LLM call failed", "element_index": None, "value": None}

    # ── Action executor ─────────────────────────────────────────────────────────

    async def _execute_action(
        self,
        page: Page,
        action: dict,
        elements: list,
        otp_sender_domain: str = "",
    ) -> str:
        """Execute LLM-chosen action via data-smart-idx selector. Returns result string."""
        act  = action.get("action", "failed")
        idx  = action.get("element_index")
        val  = action.get("value") or ""

        if act == "wait":
            await asyncio.sleep(2)
            return "waited 2s"

        if act == "scroll":
            await page.evaluate("window.scrollBy(0, Math.floor(window.innerHeight * 0.65))")
            await asyncio.sleep(0.8)
            return "scrolled"

        if act in ("done", "failed"):
            return act

        # OTP: auto-read from Gmail and fill into the indicated input
        if act == "read_otp":
            if not otp_sender_domain:
                return "otp_sender_domain not set"
            otp = await self._read_otp(otp_sender_domain)
            if otp and idx is not None:
                fill_action = {"action": "fill", "element_index": idx, "value": otp}
                return await self._execute_action(page, fill_action, elements)
            return f"OTP read {'succeeded' if otp else 'failed'}"

        if idx is None:
            return "no element_index"

        el_info  = next((e for e in elements if e.get("idx") == idx), {})
        el_text  = el_info.get("text", "")[:50]
        selector = f'[data-smart-idx="{idx}"]'

        try:
            loc = page.locator(selector).first

            visible = await loc.is_visible(timeout=6000)
            if not visible:
                return f"element [{idx}] not visible"

            await loc.scroll_into_view_if_needed()
            await asyncio.sleep(0.2)

            # File input → upload resume instead of clicking
            el_tag = el_info.get("tag", "")
            if "file" in el_tag and act in ("click", "fill"):
                resume_path = self._get_resume_path()
                if resume_path:
                    await loc.set_input_files(resume_path)
                    await asyncio.sleep(1.5)
                    return f"uploaded resume to \"{el_text}\""
                return "no resume found"

            if act == "click":
                await loc.click()
                await asyncio.sleep(0.5)
                return f"clicked \"{el_text}\""

            elif act == "fill":
                await loc.click(click_count=3)
                await asyncio.sleep(0.15)
                await loc.fill(val)
                return f"filled \"{el_text}\" = \"{val[:30]}\""

            elif act == "select":
                try:
                    await loc.select_option(label=val)
                except Exception:
                    await loc.select_option(value=val)
                return f"selected \"{val}\" in \"{el_text}\""

        except Exception as e:
            return f"error: {str(e)[:80]}"

        return "unknown act"

    # ── Main loop ───────────────────────────────────────────────────────────────

    # ── OTP helper ─────────────────────────────────────────────────────────────

    async def _read_otp(self, sender_domain: str, timeout: int = 120) -> str | None:
        """Read a verification code from Gmail. Returns OTP string or None."""
        try:
            from app.apply.email_otp import async_wait_for_otp
            print(f"[SmartApply] Waiting for OTP email from {sender_domain}...")
            otp = await async_wait_for_otp(sender_domain, timeout_seconds=timeout)
            if otp:
                print(f"[SmartApply] OTP received: {otp}")
            else:
                print("[SmartApply] OTP not received within timeout")
            return otp
        except Exception as e:
            print(f"[SmartApply] OTP read error: {e}")
            return None

    # ── Main loop ───────────────────────────────────────────────────────────────

    async def _smart_flow(
        self,
        page: Page,
        goal: str,
        context: dict = None,
        max_steps: int = 18,
        pre_wait: float = 1.0,
        otp_sender_domain: str = "",
    ) -> bool:
        """
        LLM step loop. Returns True when goal is achieved, False otherwise.

        Before each LLM call:
          - Auto-detects and solves reCAPTCHA (via 2captcha) if present
          - Snapshots page elements (injects data-smart-idx)
        On LLM action "read_otp":
          - Reads OTP from Gmail (otp_sender_domain) and fills the target input
        """
        from app.apply.captcha_solver import detect_and_solve

        history: list[dict] = []
        context = context or {}

        print(f"[SmartApply] Goal: {goal[:100]}")
        await asyncio.sleep(pre_wait)

        for step in range(max_steps):
            # Auto-solve CAPTCHA if one appeared since last action
            captcha_solved = await detect_and_solve(page)
            if captcha_solved:
                await asyncio.sleep(1.5)  # let form react before re-reading state

            state, elements = await self._get_page_state(page)
            action = await self._llm_next_action(state, goal, history, context)

            act    = action.get("action", "failed")
            reason = action.get("reason", "")
            idx    = action.get("element_index")
            val    = action.get("value", "")

            el_text = ""
            if idx is not None:
                el_text = next((e.get("text", "") for e in elements if e.get("idx") == idx), "")[:40]

            print(
                f"[SmartApply] {step+1}: {act}"
                + (f" [{idx}] \"{el_text}\"" if idx is not None else "")
                + (f" = \"{val[:30]}\"" if val else "")
                + f" — {reason[:60]}"
            )

            if act == "done":
                return True
            if act == "failed":
                print(f"[SmartApply] Cannot complete goal: {reason}")
                return False

            result = await self._execute_action(
                page, action, elements,
                otp_sender_domain=otp_sender_domain,
            )

            history.append({
                "action":       act,
                "element_idx":  idx,
                "element_text": el_text,
                "value":        val,
                "result":       result,
            })

            # Wait for page to settle after action
            try:
                await page.wait_for_load_state("networkidle", timeout=7000)
            except Exception:
                await asyncio.sleep(1.5)

        print(f"[SmartApply] Max steps ({max_steps}) reached without completing")
        return False

    # ── Convenience: smart login ────────────────────────────────────────────────

    async def _smart_login(
        self,
        page: Page,
        platform: str,
        home_url: str,
        login_url: str,
        email: str,
        password: str,
        otp_sender_domain: str = "",
        extra_context: dict = None,
    ) -> bool:
        """
        Check home page for active session; if not found, navigate to login
        page and use _smart_flow to complete the login.

        otp_sender_domain: e.g. "naukri.com" — passed to Gmail OTP reader
        if the login requires email verification.
        """
        await page.goto(home_url, wait_until="domcontentloaded")
        await asyncio.sleep(2)

        # Quick session check — single LLM call
        state, _ = await self._get_page_state(page)
        check = await self._llm_next_action(
            state,
            goal=(
                f"Is the user already logged into {platform}? "
                "If you see a user avatar, profile name, dashboard, or feed — respond done. "
                "If you see a Login / Sign In button or login form — respond failed."
            ),
            history=[],
            context={},
        )
        if check.get("action") == "done":
            print(f"[SmartApply] {platform}: session active")
            return True

        print(f"[SmartApply] {platform}: logging in...")
        await page.goto(login_url, wait_until="domcontentloaded")
        await asyncio.sleep(1.5)

        login_ctx = {"email": email, "password": password}
        if extra_context:
            login_ctx.update(extra_context)

        return await self._smart_flow(
            page,
            goal=(
                f"Log into {platform} with the credentials from context. "
                "Find the email/username/phone field and fill it with the email (or phone if the field asks for phone). "
                "If there is a 'Continue' or 'Next' button after email, click it. "
                "Then fill the password field and click Login / Sign In. "
                "If an OTP/verification code field appears, use read_otp action on that input field. "
                "Once you see a dashboard, feed, or home page with no login form, respond done."
            ),
            context=login_ctx,
            max_steps=15,
            pre_wait=0.5,
            otp_sender_domain=otp_sender_domain,
        )
