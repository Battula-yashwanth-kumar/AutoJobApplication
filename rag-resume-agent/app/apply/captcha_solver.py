# Shared CAPTCHA solver for all apply handlers.
#
# Supports:
#   - reCAPTCHA v2 (checkbox + invisible) via 2captcha.com
#   - hCaptcha detection (logs, not solved — extend later)
#
# Auto-detection: detect_and_solve(page) inspects the live DOM for
# [data-sitekey] and iframe[src*="recaptcha"] / iframe[src*="hcaptcha"],
# solves via 2captcha, then injects the token and fires the callback.
#
# Cost: ~$0.001 per reCAPTCHA solve (2captcha pricing).

import asyncio
import os

import httpx

_KEY = os.getenv("TWOCAPTCHA_API_KEY", "")

_SUBMIT_URL = "https://2captcha.com/in.php"
_RESULT_URL = "https://2captcha.com/res.php"


async def solve_recaptcha_v2(page_url: str, site_key: str) -> str | None:
    """
    Submit a reCAPTCHA v2 challenge to 2captcha and return the token.
    Returns None if 2captcha key is missing, submission fails, or times out.
    """
    if not _KEY:
        print("[Captcha] TWOCAPTCHA_API_KEY not set")
        return None

    async with httpx.AsyncClient(timeout=20) as client:
        try:
            resp = await client.post(
                _SUBMIT_URL,
                data={
                    "key":       _KEY,
                    "method":    "userrecaptcha",
                    "googlekey": site_key,
                    "pageurl":   page_url,
                    "json":      1,
                },
            )
            data = resp.json()
        except Exception as e:
            print(f"[Captcha] Submit request failed: {e}")
            return None

        if data.get("status") != 1:
            print(f"[Captcha] 2captcha rejected task: {data}")
            return None

        task_id = data["request"]
        print(f"[Captcha] Task {task_id} submitted — waiting for solution...")

        # Poll up to 90 s (18 × 5 s)
        for _ in range(18):
            await asyncio.sleep(5)
            try:
                poll = await client.get(
                    _RESULT_URL,
                    params={"key": _KEY, "action": "get", "id": task_id, "json": 1},
                )
                result = poll.json()
            except Exception as e:
                print(f"[Captcha] Poll error: {e}")
                continue

            if result.get("status") == 1:
                token = result["request"]
                print("[Captcha] reCAPTCHA solved")
                return token

            if result.get("request") not in ("CAPCHA_NOT_READY", "CAPTCHA_NOT_READY"):
                print(f"[Captcha] 2captcha error: {result}")
                return None

        print("[Captcha] Timed out waiting for solution")
        return None


async def detect_and_solve(page) -> bool:
    """
    Detect reCAPTCHA / hCaptcha on the page and auto-solve if possible.
    Returns True if a CAPTCHA was detected AND solved, False otherwise.

    Call this before each LLM step — it's a no-op when no CAPTCHA is present.
    """
    try:
        result = await page.evaluate(r"""() => {
            // reCAPTCHA v2: [data-sitekey] div or iframe src
            let el = document.querySelector('[data-sitekey]');
            if (el) return { type: 'recaptcha', key: el.getAttribute('data-sitekey') };

            const frame = [...document.querySelectorAll('iframe')].find(
                f => f.src && (f.src.includes('recaptcha') || f.src.includes('google.com/recaptcha'))
            );
            if (frame) {
                const m = frame.src.match(/[?&]k=([^&]+)/);
                if (m) return { type: 'recaptcha', key: m[1] };
            }

            // hCaptcha
            const hel = document.querySelector('.h-captcha, [data-hcaptcha-sitekey]');
            if (hel) return { type: 'hcaptcha', key: hel.getAttribute('data-sitekey') || hel.getAttribute('data-hcaptcha-sitekey') };

            return null;
        }""")

        if not result:
            return False

        captcha_type = result.get("type")
        site_key     = result.get("key", "")

        if captcha_type == "hcaptcha":
            print("[Captcha] hCaptcha detected — not yet supported, skipping")
            return False

        if captcha_type != "recaptcha" or not site_key:
            return False

        print(f"[Captcha] reCAPTCHA detected (sitekey={site_key[:24]}…)")
        token = await solve_recaptcha_v2(page.url, site_key)
        if not token:
            return False

        # Inject token + fire callback
        await page.evaluate("""(token) => {
            // Fill all g-recaptcha-response textareas
            document.querySelectorAll('textarea[id*="g-recaptcha-response"], textarea[name*="g-recaptcha-response"]')
                .forEach(el => { el.innerHTML = token; el.value = token; });

            // Fire grecaptcha callback (v2 checkbox)
            try {
                const cfg = window.___grecaptcha_cfg;
                if (cfg && cfg.clients) {
                    Object.values(cfg.clients).forEach(client => {
                        const cb = client.callback || client.l;
                        if (typeof cb === 'function') cb(token);
                    });
                }
            } catch (_) {}
        }""", token)

        await asyncio.sleep(1.0)
        print("[Captcha] Token injected and callback fired")
        return True

    except Exception as e:
        print(f"[Captcha] detect_and_solve error: {e}")
        return False
