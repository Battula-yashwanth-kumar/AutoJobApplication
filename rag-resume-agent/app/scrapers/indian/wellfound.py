"""
Wellfound (formerly AngelList Talent) — Startup & tech jobs.

Three-layer DataDome bypass (no proxy needed):

  Layer 1 — playwright-stealth: comprehensive 30+ fingerprint patches
             (canvas, WebGL, AudioContext, fonts, permissions, etc.)
             Handles DataDome rt:i invisible JS challenge.

  Layer 2 — nodriver: undetected Chrome via real CDP, completely different
             from standard Playwright — DataDome cannot detect automation.

  Layer 3 — Informative skip: if both fail, log how to fix.
"""

import asyncio
import json
import re
import urllib.parse

from app.scrapers.base import JobSource, ScrapedJob

BASE_URL = "https://wellfound.com"
USER_AGENT  = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


# ── JSON parsers (shared by both layers) ─────────────────────────────────────

def _is_datadome_page(html: str) -> bool:
    return "captcha-delivery.com" in html.lower()


def _parse_html(html: str, fallback_location: str) -> list[ScrapedJob]:
    return _parse_next_data(html, fallback_location) or _parse_json_ld(html, fallback_location)


def _parse_next_data(html: str, fallback_location: str) -> list[ScrapedJob]:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []
    page_props = (data.get("props") or {}).get("pageProps") or {}
    apollo = page_props.get("apolloState") or {}
    jobs: list[ScrapedJob] = []
    _walk(page_props, jobs, apollo, fallback_location, depth=0)
    return jobs


def _walk(obj, jobs: list, apollo: dict, location: str, depth: int):
    if depth > 10:
        return
    if isinstance(obj, dict):
        if "__ref" in obj:
            _walk(apollo.get(obj["__ref"]) or {}, jobs, apollo, location, depth + 1)
            return
        title = (obj.get("title") or "").strip()
        if title and len(title) > 3:
            co_obj = obj.get("startup") or obj.get("company") or obj.get("hiringCompany") or {}
            if isinstance(co_obj, dict) and "__ref" in co_obj:
                co_obj = apollo.get(co_obj["__ref"]) or {}
            company = (co_obj.get("name") if isinstance(co_obj, dict) else None) or "Unknown"
            slug = obj.get("slug") or str(obj.get("id") or "")
            link = obj.get("url") or obj.get("applyUrl") or (
                f"{BASE_URL}/jobs/{slug}" if slug else ""
            )
            if link and company != "Unknown":
                locs = obj.get("locationNames") or []
                job_loc = ", ".join(locs) if locs else ("Remote" if obj.get("remote") else location)
                jobs.append(ScrapedJob(
                    title=title, company=company,
                    description=str(obj.get("description") or f"{title} at {company}")[:3000],
                    link=link, apply_url=link, platform="wellfound", location=job_loc,
                ))
                return
        for v in obj.values():
            _walk(v, jobs, apollo, location, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _walk(item, jobs, apollo, location, depth + 1)


def _parse_json_ld(html: str, fallback_location: str) -> list[ScrapedJob]:
    jobs: list[ScrapedJob] = []
    for m in re.finditer(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL):
        try:
            ld = json.loads(m.group(1))
            items = ld if isinstance(ld, list) else [ld]
            for item in items:
                if item.get("@type") != "JobPosting":
                    continue
                title   = (item.get("title") or item.get("name") or "").strip()
                company = (item.get("hiringOrganization") or {}).get("name", "Unknown")
                link    = item.get("url") or item.get("@id") or ""
                if not title or not link:
                    continue
                loc_obj  = item.get("jobLocation") or {}
                addr     = (loc_obj.get("address") or {}) if isinstance(loc_obj, dict) else {}
                loc_text = addr.get("addressLocality") or addr.get("addressRegion") or fallback_location
                jobs.append(ScrapedJob(
                    title=title, company=company,
                    description=str(item.get("description") or f"{title} at {company}")[:3000],
                    link=link, apply_url=link, platform="wellfound", location=loc_text,
                ))
        except Exception:
            continue
    return jobs


# ── Layer 1: playwright-stealth ───────────────────────────────────────────────

async def _scrape_with_playwright_stealth(queries: list[str], locations: list[str]) -> list[ScrapedJob]:
    """
    Use playwright-stealth (30+ fingerprint patches) to bypass DataDome.
    Patches: canvas, WebGL, AudioContext, fonts, permissions, timing, etc.
    """
    from playwright.async_api import async_playwright
    from playwright_stealth import Stealth

    # Apply stealth to the CONTEXT for maximum coverage
    stealth_obj = Stealth(
        hairline=True,
        chrome_runtime=True,
        navigator_webdriver=True,
        navigator_plugins=True,
        navigator_languages=True,
        webgl_vendor=True,
        navigator_languages_override=("en-US", "en"),
        navigator_platform_override="Win32",
    )
    results: list[ScrapedJob] = []
    seen:    set[str]          = set()

    async with async_playwright() as pw:
        # Use real Google Chrome binary (not Chromium) — much harder for DataDome to detect
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--window-size=1366,768",
            ],
        )
        ctx = await browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1366, "height": 768},
            locale="en-US",
            timezone_id="America/New_York",
            color_scheme="light",
            device_scale_factor=1,
        )
        # Apply stealth to the whole context (all pages, init scripts)
        await stealth_obj.apply_stealth_async(ctx)
        page = await ctx.new_page()

        await ctx.route(
            "**/*.{png,jpg,jpeg,gif,svg,ico,woff,woff2,ttf,mp4,webp}",
            lambda route: route.abort(),
        )

        # Warm up on homepage
        try:
            print("[Wellfound/Stealth] Loading homepage...")
            await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=20000)
            await asyncio.sleep(3)
            print(f"[Wellfound/Stealth] Homepage: {await page.title()}")
        except Exception:
            pass

        for query in queries:
            for location in locations:
                url = _build_url(query, location)
                print(f"[Wellfound/Stealth] {url}")
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=35000)
                    await asyncio.sleep(5)
                except Exception as e:
                    print(f"[Wellfound/Stealth] Nav error: {e}")
                    continue

                html = await page.content()
                if _is_datadome_page(html):
                    print("[Wellfound/Stealth] DataDome still blocking — trying nodriver layer...")
                    await ctx.close()
                    return None   # Signal: try next layer

                jobs = _parse_html(html, location)
                if not jobs:
                    # Inline DOM fallback
                    link_els = await page.locator('a[href*="/jobs/"]').all()
                    for el in link_els[:40]:
                        try:
                            href = (await el.get_attribute("href") or "").strip()
                            text = (await el.inner_text()).strip()
                            if not href or not text or len(text) < 4:
                                continue
                            if not href.startswith("http"):
                                href = BASE_URL + href
                            if href.rstrip("/") not in seen:
                                jobs.append(ScrapedJob(
                                    title=text[:120], company="Unknown",
                                    description=f"{text[:120]} in {location}",
                                    link=href, apply_url=href,
                                    platform="wellfound", location=location,
                                ))
                        except Exception:
                            continue

                for j in jobs:
                    if j.link not in seen:
                        seen.add(j.link)
                        results.append(j)
                print(f"[Wellfound/Stealth] '{query}': {len(jobs)} jobs")
                await asyncio.sleep(2)

        await ctx.close()

    return results


# ── Layer 2: nodriver ─────────────────────────────────────────────────────────

async def _scrape_with_nodriver(queries: list[str], locations: list[str]) -> list[ScrapedJob]:
    """
    Use nodriver (undetected Chrome via real CDP).
    Different from Playwright — bypasses all Playwright-specific detection vectors.
    """
    try:
        import nodriver as uc
    except ImportError:
        print("[Wellfound/nodriver] nodriver not installed")
        return []

    results: list[ScrapedJob] = []
    seen:    set[str]          = set()

    try:
        browser = await uc.start(
            headless=True,
            browser_args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--window-size=1366,768",
                "--lang=en-US",
            ],
        )

        for query in queries:
            for location in locations:
                url = _build_url(query, location)
                print(f"[Wellfound/nodriver] {url}")
                try:
                    tab = await browser.get(url)
                    await asyncio.sleep(5)
                    html = await tab.get_content()

                    if _is_datadome_page(html):
                        print("[Wellfound/nodriver] DataDome challenge — waiting 8s for auto-pass...")
                        await asyncio.sleep(8)
                        html = await tab.get_content()

                    if not _is_datadome_page(html):
                        jobs = _parse_html(html, location)
                        for j in jobs:
                            if j.link not in seen:
                                seen.add(j.link)
                                results.append(j)
                        print(f"[Wellfound/nodriver] '{query}': {len(jobs)} jobs")
                    else:
                        print("[Wellfound/nodriver] Still blocked")

                except Exception as e:
                    print(f"[Wellfound/nodriver] Error: {e}")

        browser.stop()

    except Exception as e:
        print(f"[Wellfound/nodriver] Browser start error: {e}")

    return results


# ── URL builder ───────────────────────────────────────────────────────────────

def _build_url(query: str, location: str) -> str:
    q = urllib.parse.quote_plus(query)
    url = f"{BASE_URL}/jobs?role={q}"
    if location.lower() not in ("india", "remote", "work-from-home", "anywhere"):
        url += "&location=" + urllib.parse.quote_plus(location)
    return url


# ── Main scraper ──────────────────────────────────────────────────────────────

class WellfoundScraper(JobSource):
    """
    Wellfound scraper with two-layer DataDome bypass:
    - Layer 1: playwright-stealth (comprehensive 30+ fingerprint patches)
    - Layer 2: nodriver (real undetected Chrome CDP)
    """
    platform = "wellfound"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        # Layer 1: playwright-stealth
        results = await _scrape_with_playwright_stealth(queries, locations)

        if results is None:
            # DataDome still blocked playwright-stealth → try nodriver
            print("[Wellfound] Trying nodriver (undetected Chrome)...")
            results = await _scrape_with_nodriver(queries, locations)

        if results:
            print(f"[Wellfound] Total: {len(results)} unique jobs")
            return results

        print("[Wellfound] Both bypass layers blocked by DataDome on /jobs routes")
        print("[Wellfound] Note: Wellfound jobs appear in Adzuna results (already running)")
        print("[Wellfound] To enable direct scraping: add residential proxy to 2captcha DataDome solver")
        return []
