"""
Freshersworld — India's largest fresher/entry-level job board.

Uses curl_cffi (Chrome TLS impersonation) + multi-strategy HTML parsing.
Falls back to Playwright if Cloudflare/CAPTCHA is detected.
"""

import asyncio
import json
import re
import os

from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from app.scrapers.base import JobSource, ScrapedJob

BASE = "https://www.freshersworld.com"

_HEADERS = {
    "Accept":                  "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language":         "en-IN,en-US;q=0.9,en;q=0.8",
    "Accept-Encoding":         "gzip, deflate, br",
    "Cache-Control":           "no-cache",
    "Sec-Ch-Ua":               '"Chromium";v="120","Google Chrome";v="120","Not-A.Brand";v="99"',
    "Sec-Ch-Ua-Mobile":        "?0",
    "Sec-Ch-Ua-Platform":      '"Windows"',
    "Sec-Fetch-Dest":          "document",
    "Sec-Fetch-Mode":          "navigate",
    "Sec-Fetch-Site":          "none",
    "Upgrade-Insecure-Requests": "1",
    "Referer":                 "https://www.freshersworld.com/",
}

_STEALTH = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
delete navigator.__proto__.webdriver;
window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };
Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en','en-IN']});
"""

PROFILE_DIR = "data/freshersworld_profile"


def _slugify(text: str) -> str:
    return re.sub(r"\s+", "-", text.strip().lower())


def _resolve_location(location: str) -> str:
    """
    Freshersworld needs a single city.
    When the pipeline passes all locations joined (e.g. 'Hyderabad,Bangalore,Remote,India'),
    pick the first specific city, falling back to India-wide search.
    """
    if ',' not in location:
        return location.strip()
    parts = [p.strip() for p in location.split(',')]
    specific = next(
        (p for p in parts if p.lower() not in ('india', 'remote', 'work-from-home', 'anywhere', '')),
        None,
    )
    return specific or 'India'


def _build_url(query: str, location: str) -> str:
    q_slug = _slugify(query)
    city   = _resolve_location(location)
    l_slug = _slugify(city)
    if l_slug in ("india", "remote", "work-from-home", "anywhere"):
        return f"{BASE}/jobs/jobsearch/{q_slug}-jobs"
    return f"{BASE}/jobs/jobsearch/{q_slug}-jobs-in-{l_slug}"


# ── Multi-strategy card parsers ───────────────────────────────────────────────

def _extract_link(card: "BeautifulSoup.Tag") -> str:
    """Try several selector strategies to find the job detail URL."""
    strategies = [
        lambda c: c.select_one(".view-apply-button a"),
        lambda c: c.select_one("a.apply-btn"),
        lambda c: c.select_one("a[href*='/jobs/']"),
        lambda c: c.select_one("a.job-title-link"),
        lambda c: c.select_one("h2 a, h3 a, h4 a"),
        lambda c: c.find("a", href=re.compile(r"/jobs/")),
    ]
    for fn in strategies:
        try:
            el = fn(card)
            if el:
                href = el.get("href", "").strip()
                if href and href != "#":
                    if not href.startswith("http"):
                        href = BASE + href
                    return href
        except Exception:
            continue
    # Try job_display_url attribute on the container itself
    attr = card.get("job_display_url") or card.get("data-url") or ""
    return attr.strip()


def _extract_title(card: "BeautifulSoup.Tag") -> str:
    strategies = [
        lambda c: c.select_one(".seo_title"),
        lambda c: c.select_one(".job-title"),
        lambda c: c.select_one("h2.title, h3.title, h4.title"),
        lambda c: c.select_one("[class*='job-title']"),
        lambda c: c.select_one("h2 a, h3 a"),
        lambda c: c.select_one(".job_title"),
    ]
    for fn in strategies:
        try:
            el = fn(card)
            if el:
                raw = el.get_text(strip=True)
                # Strip "Jobs Opening in …" suffix (with or without leading space)
                title = re.split(r"\s*Jobs Opening in\s+", raw, maxsplit=1)[0].strip()
                if title:
                    return title
        except Exception:
            continue
    return ""


def _extract_company(card: "BeautifulSoup.Tag") -> str:
    strategies = [
        lambda c: c.select_one("h3.company-name"),
        lambda c: c.select_one("h3.latest-jobs-title"),
        lambda c: c.select_one(".company-name"),
        lambda c: c.select_one("[class*='company']"),
        lambda c: c.select_one("span.company"),
    ]
    for fn in strategies:
        try:
            el = fn(card)
            if el:
                text = el.get_text(strip=True)
                if text:
                    return text
        except Exception:
            continue
    return "Unknown"


def _extract_location(card: "BeautifulSoup.Tag", fallback: str) -> str:
    # Try anchor tags inside .job-location
    loc_links = card.select(".job-location a")
    if loc_links:
        return ", ".join(a.get_text(strip=True) for a in loc_links if a.get_text(strip=True))
    strategies = [
        lambda c: c.select_one(".job-location"),
        lambda c: c.select_one("[class*='location']"),
        lambda c: c.select_one(".loc"),
    ]
    for fn in strategies:
        try:
            el = fn(card)
            if el:
                text = el.get_text(strip=True)
                if text:
                    return text
        except Exception:
            continue
    return fallback


def _parse_html(html: str, query: str, location: str) -> list[ScrapedJob]:
    """Parse Freshersworld job listings from HTML using multi-strategy selectors."""
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[ScrapedJob] = []

    # ── Strategy A: known card container classes ──────────────────────────────
    card_selectors = [
        ".job-container",
        ".jobs-container",
        ".job-listing",
        "[class*='job-container']",
        "[class*='job-card']",
        "li.job-item",
        "div.job",
    ]
    cards = []
    for sel in card_selectors:
        cards = soup.select(sel)
        if cards:
            break

    # ── Strategy B: JSON-LD structured data ───────────────────────────────────
    if not cards:
        for ld_tag in soup.find_all("script", type="application/ld+json"):
            try:
                ld = json.loads(ld_tag.string or "")
                items = ld if isinstance(ld, list) else [ld]
                for item in items:
                    if item.get("@type") != "JobPosting":
                        continue
                    title   = (item.get("title") or item.get("name") or "").strip()
                    company = (item.get("hiringOrganization") or {}).get("name", "Unknown")
                    link    = item.get("url") or item.get("@id") or ""
                    if not title or not link:
                        continue
                    loc_data = item.get("jobLocation") or {}
                    addr     = (loc_data.get("address") or {}) if isinstance(loc_data, dict) else {}
                    loc_text = addr.get("addressLocality") or addr.get("addressRegion") or location
                    desc     = str(item.get("description") or f"{title} at {company}")[:3000]
                    jobs.append(ScrapedJob(
                        title=title, company=company, description=desc,
                        link=link, apply_url=link, platform="freshersworld", location=loc_text,
                    ))
            except Exception:
                continue
        if jobs:
            return jobs

    # ── Strategy C: parse cards ───────────────────────────────────────────────
    seen: set[str] = set()
    for card in cards[:25]:
        try:
            link = _extract_link(card)
            if not link or link in seen:
                continue
            title = _extract_title(card)
            if not title:
                continue

            company  = _extract_company(card)
            loc_text = _extract_location(card, location)

            # Salary
            salary = None
            for sal_sel in [".qualifications.display-block", ".salary", "[class*='salary']", ".package"]:
                sal_el = card.select_one(sal_sel)
                if sal_el:
                    txt = sal_el.get_text(strip=True)
                    if txt and re.search(r"\d", txt):
                        salary = txt
                        break

            # Description snippet
            desc_parts = [f"{title} at {company} in {loc_text}."]
            for desc_sel in [".desc", ".job-desc", "[class*='description']", ".snippet"]:
                desc_el = card.select_one(desc_sel)
                if desc_el:
                    snippet = desc_el.get_text(strip=True)
                    if snippet:
                        desc_parts.append(snippet)
                    break

            # Experience
            for exp_sel in [".experience", "[class*='exp']"]:
                exp_el = card.select_one(exp_sel)
                if exp_el:
                    exp_txt = exp_el.get_text(strip=True)
                    if exp_txt:
                        desc_parts.append(f"Experience: {exp_txt}")
                    break

            if salary:
                desc_parts.append(f"Salary: {salary}")

            seen.add(link)
            jobs.append(ScrapedJob(
                title=title,
                company=company,
                description=" ".join(desc_parts)[:3000],
                link=link,
                apply_url=link,
                platform="freshersworld",
                location=loc_text,
                salary=salary,
            ))
        except Exception:
            continue

    # ── Strategy D: generic link extraction ───────────────────────────────────
    if not jobs:
        seen_d: set[str] = set()
        for a_tag in soup.find_all("a", href=re.compile(r"/jobs/detail/")):
            try:
                href = a_tag.get("href", "").strip()
                if not href or href in seen_d:
                    continue
                if not href.startswith("http"):
                    href = BASE + href
                text = a_tag.get_text(strip=True)
                if not text or len(text) < 3:
                    continue
                seen_d.add(href)
                jobs.append(ScrapedJob(
                    title=text[:120], company="Unknown",
                    description=f"{text[:120]} — {query} in {location}",
                    link=href, apply_url=href, platform="freshersworld", location=location,
                ))
            except Exception:
                continue

    return jobs


# ── Main scraper ──────────────────────────────────────────────────────────────

class FreshersworldScraper(JobSource):
    platform = "freshersworld"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results = await self._try_http(queries, locations)
        if results:
            print(f"[Freshersworld] Total: {len(results)} unique jobs")
            return results

        # If HTTP is blocked (Cloudflare/Captcha), try Playwright
        print("[Freshersworld] HTTP blocked — trying Playwright fallback...")
        results = await self._try_playwright(queries, locations)
        print(f"[Freshersworld] Total: {len(results)} unique jobs")
        return results

    # ── Strategy 1: curl_cffi ────────────────────────────────────────────────

    async def _try_http(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()
        blocked = False

        async with AsyncSession(impersonate="chrome120") as client:
            for query in queries:
                if blocked:
                    break
                for location in locations:
                    url = _build_url(query, location)
                    print(f"[Freshersworld] GET {url}")

                    try:
                        resp = await client.get(url, headers=_HEADERS, timeout=25)
                    except Exception as e:
                        print(f"[Freshersworld] HTTP error: {e}")
                        return []

                    if resp.status_code in (403, 429, 503, 401):
                        print(f"[Freshersworld] HTTP {resp.status_code} — blocked")
                        blocked = True
                        break

                    body = resp.text
                    if len(body) < 500:
                        print("[Freshersworld] Very short response — possibly blocked")
                        blocked = True
                        break

                    # Detect Cloudflare challenge page
                    if "cf-browser-verification" in body or "Just a moment" in body:
                        print("[Freshersworld] Cloudflare challenge detected")
                        blocked = True
                        break

                    batch = _parse_html(body, query, location)
                    if not batch:
                        print(f"[Freshersworld] No cards for '{query}' — selectors may have changed")
                    else:
                        print(f"[Freshersworld] '{query}' @ '{location}': {len(batch)} cards")

                    for job in batch:
                        if job.link not in seen_links:
                            seen_links.add(job.link)
                            results.append(job)

                    await asyncio.sleep(1.5)

        return [] if blocked else results

    # ── Strategy 2: Playwright fallback ─────────────────────────────────────

    async def _try_playwright(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        from playwright.async_api import async_playwright

        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with async_playwright() as pw:
            os.makedirs(PROFILE_DIR, exist_ok=True)
            ctx = await pw.chromium.launch_persistent_context(
                user_data_dir=PROFILE_DIR,
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ],
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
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
                    url = _build_url(query, location)
                    print(f"[Freshersworld/PW] {url}")
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                        await asyncio.sleep(3)
                    except Exception as e:
                        print(f"[Freshersworld/PW] Nav error: {e}")
                        continue

                    html  = await page.content()
                    batch = _parse_html(html, query, location)
                    print(f"[Freshersworld/PW] '{query}' @ '{location}': {len(batch)} jobs")
                    for job in batch:
                        if job.link not in seen_links:
                            seen_links.add(job.link)
                            results.append(job)
                    await asyncio.sleep(2)

            await ctx.close()

        return results
