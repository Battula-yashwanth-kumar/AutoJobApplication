import os
import re
import asyncio
import httpx
from playwright.async_api import async_playwright, Page
from app.scrapers.base import JobSource, ScrapedJob

_TWOCAPTCHA_KEY  = os.getenv("TWOCAPTCHA_API_KEY", "")
# Naukri's reCAPTCHA v2 site key (extracted from their page JS)
_NAUKRI_RECAPTCHA_SITEKEY = "6LexQiEqAAAAAIRL1i9mXrrZkUN_RTQMsgGgJBUL"

_STEALTH = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
delete navigator.__proto__.webdriver;
"""


# ── 2captcha reCAPTCHA solver ─────────────────────────────────────────────────

async def _solve_recaptcha_2captcha(page_url: str) -> str | None:
    """
    Submit a reCAPTCHA v2 task to 2captcha and wait for the token (~30-60s).
    Returns the g-recaptcha-response token, or None if solving fails.
    """
    api_key = _TWOCAPTCHA_KEY
    if not api_key:
        return None

    async with httpx.AsyncClient(timeout=120) as client:
        # Step 1: submit task
        try:
            r = await client.post(
                "https://2captcha.com/in.php",
                data={
                    "key":       api_key,
                    "method":    "userrecaptcha",
                    "googlekey": _NAUKRI_RECAPTCHA_SITEKEY,
                    "pageurl":   page_url,
                    "json":      1,
                },
            )
            payload = r.json()
            if payload.get("status") != 1:
                print(f"[Naukri/2captcha] Submit failed: {payload}")
                return None
            task_id = payload["request"]
            print(f"[Naukri/2captcha] Task submitted -> id={task_id}, waiting for solve...")
        except Exception as e:
            print(f"[Naukri/2captcha] Submit error: {e}")
            return None

        # Step 2: poll for result (every 5s, up to 90s)
        for _ in range(18):
            await asyncio.sleep(5)
            try:
                r2 = await client.get(
                    "https://2captcha.com/res.php",
                    params={"key": api_key, "action": "get", "id": task_id, "json": 1},
                )
                result = r2.json()
                if result.get("status") == 1:
                    token = result["request"]
                    print(f"[Naukri/2captcha] CAPTCHA solved!")
                    return token
                elif result.get("request") == "CAPCHA_NOT_READY":
                    continue
                else:
                    print(f"[Naukri/2captcha] Error: {result}")
                    return None
            except Exception as e:
                print(f"[Naukri/2captcha] Poll error: {e}")

    print("[Naukri/2captcha] Timeout waiting for CAPTCHA solution")
    return None


# ── DOM parser ────────────────────────────────────────────────────────────────

async def _parse_cards(page: Page) -> list[ScrapedJob]:
    results: list[ScrapedJob] = []
    try:
        await page.wait_for_selector(".srp-jobtuple-wrapper", timeout=15000)
    except Exception:
        print("[Naukri] Job cards did not load after CAPTCHA solve")
        return []

    cards = await page.locator(".srp-jobtuple-wrapper").all()
    for card in cards[:20]:
        try:
            title_el = card.locator("h2 a.title").first
            title    = (await title_el.inner_text()).strip()
            link     = (await title_el.get_attribute("href") or "").strip()
            if not title or not link:
                continue

            comp_el = card.locator("a.comp-name").first
            company = (await comp_el.inner_text()).strip() if await comp_el.count() > 0 else "Unknown"

            desc_el = card.locator(".job-desc").first
            desc    = (await desc_el.inner_text()).strip() if await desc_el.count() > 0 else f"{title} at {company}"

            loc_el  = card.locator(".locWdth").first
            location = (
                (await loc_el.get_attribute("title") or await loc_el.inner_text()).strip()
                if await loc_el.count() > 0 else "India"
            )

            exp_el = card.locator(".expwdth").first
            if await exp_el.count() > 0:
                exp  = (await exp_el.get_attribute("title") or await exp_el.inner_text()).strip()
                desc += f" | Experience: {exp}"

            tags = await card.locator(".tags-gt .tag-li").all_inner_texts()
            if tags:
                desc += " | Skills: " + ", ".join(t.strip() for t in tags if t.strip())

            results.append(ScrapedJob(
                title=title,
                company=company,
                description=desc[:3000],
                link=link,
                apply_url=link,
                platform="naukri",
                location=location,
            ))
        except Exception:
            continue

    return results


# ── Main scraper ──────────────────────────────────────────────────────────────

class NaukriScraper(JobSource):
    """
    Naukri — India's largest job board.

    Requires a 2captcha API key to bypass Naukri's reCAPTCHA v2 protection.
    Cost: ~$1/month at typical scraping frequency.

    Setup:
      1. Register at https://2captcha.com  (prepaid, minimum $3 top-up)
      2. Get API key from your 2captcha profile
      3. Add to .env:  TWOCAPTCHA_API_KEY=your_key_here
    """
    platform = "naukri"

    def _build_url(self, query: str, location: str) -> str:
        q_slug = re.sub(r"\s+", "-", query.strip().lower())
        l_slug = re.sub(r"\s+", "-", location.strip().lower())
        if l_slug in ("india", "remote", "work-from-home"):
            return f"https://www.naukri.com/{q_slug}-jobs"
        return f"https://www.naukri.com/{q_slug}-jobs-in-{l_slug}"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        if not _TWOCAPTCHA_KEY:
            print("[Naukri] Skipped — TWOCAPTCHA_API_KEY not set in .env")
            print("[Naukri] Register prepaid at https://2captcha.com (min $3 top-up, ~$1/month usage)")
            return []

        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                channel="chrome",
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
            ctx = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 800},
                locale="en-IN",
                timezone_id="Asia/Kolkata",
            )
            await ctx.add_init_script(_STEALTH)
            await ctx.route(
                "**/*.{png,jpg,jpeg,gif,svg,ico,woff,woff2,ttf,mp4,webp}",
                lambda route: route.abort(),
            )
            page = await ctx.new_page()

            for query in queries:
                for location in locations:
                    url = self._build_url(query, location)
                    print(f"[Naukri] Scraping: {url}")

                    try:
                        await page.goto(url, timeout=30000, wait_until="domcontentloaded")
                        await page.wait_for_timeout(3000)
                    except Exception as e:
                        print(f"[Naukri] Navigation failed: {e}")
                        continue

                    # ── CAPTCHA check ─────────────────────────────────────────
                    is_captcha = (
                        "captcha" in page.url.lower()
                        or await page.locator("iframe[src*='recaptcha']").count() > 0
                        or await page.locator("#captcha").count() > 0
                    )

                    if is_captcha:
                        print(f"[Naukri] CAPTCHA detected → solving via 2captcha...")
                        token = await _solve_recaptcha_2captcha(page.url)

                        if token:
                            # Inject solved token and trigger Naukri's callback
                            await page.evaluate(f"""
                                (() => {{
                                    // Set the hidden g-recaptcha-response field
                                    const resp = document.getElementById('g-recaptcha-response');
                                    if (resp) resp.value = '{token}';

                                    // Also set any textarea used by recaptcha
                                    document.querySelectorAll('textarea[name="g-recaptcha-response"]')
                                        .forEach(el => el.value = '{token}');

                                    // Fire Naukri's recaptcha success callback if registered
                                    if (window.recaptchaCallback) window.recaptchaCallback('{token}');
                                    if (window.onRecaptchaSuccess) window.onRecaptchaSuccess('{token}');

                                    // Try the grecaptcha object callback
                                    if (window.grecaptcha) {{
                                        try {{
                                            const id = window.grecaptcha.render ? 0 : undefined;
                                            if (id !== undefined) window.grecaptcha.execute();
                                        }} catch(e) {{}}
                                    }}

                                    // Submit the captcha form if there is one
                                    const form = document.querySelector('form#captcha-form, form[action*="captcha"]');
                                    if (form) form.submit();
                                }})();
                            """)
                            await page.wait_for_timeout(5000)
                            print("[Naukri] CAPTCHA token injected, waiting for page reload...")
                        else:
                            print("[Naukri] 2captcha solve failed, skipping this URL")
                            continue

                    page_jobs = await _parse_cards(page)
                    for job in page_jobs:
                        if job.link not in seen_links:
                            seen_links.add(job.link)
                            results.append(job)

                    await page.wait_for_timeout(2000)

            await browser.close()

        print(f"[Naukri] Total: {len(results)} unique jobs")
        return results
