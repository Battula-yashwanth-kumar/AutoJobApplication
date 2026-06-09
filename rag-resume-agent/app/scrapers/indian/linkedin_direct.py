"""
LinkedIn Direct Scraper — Playwright-based, dedicated dummy account.

Capabilities:
  1. Job listings — paginated (3 pages × 25 = 75 per query/location)
  2. Hiring posts — "we are hiring", "job opening", etc. from content search
  3. 2FA wait — if LinkedIn sends a verification, waits up to 3 minutes
     for the user to approve on their phone before falling back to guest mode

Credential setup:
  Settings → Account Manager → LinkedIn (Scraper)  [platform key: linkedin_scraper]
  Use a SEPARATE dummy account — NOT your main LinkedIn.

Target: 200-300+ items per run across all queries + locations.
"""

import asyncio
import os
import re
import time
import urllib.parse

from app.scrapers.base import JobSource, ScrapedJob

PROFILE_DIR = "data/linkedin_scraper_profile"
LOGIN_URL   = "https://www.linkedin.com/login"
JOBS_BASE   = "https://www.linkedin.com/jobs/search/"
CONTENT_BASE = "https://www.linkedin.com/search/results/content/"

# Jobs per LinkedIn page
JOBS_PER_PAGE = 25
# Pages to scrape per query+location combo (25 × 3 = 75 each)
MAX_PAGES     = 3
# 2FA wait: poll every N seconds, give up after TIMEOUT seconds
POLL_INTERVAL   = 10
CHECKPOINT_TIMEOUT = 180   # 3 minutes


def _get_scraper_credentials() -> tuple[str, str]:
    try:
        from app.apply.account_store import get_email, get_password
        email    = get_email("linkedin_scraper")    or os.getenv("LINKEDIN_SCRAPER_EMAIL", "")
        password = get_password("linkedin_scraper") or os.getenv("LINKEDIN_SCRAPER_PASSWORD", "")
        return email, password
    except Exception:
        return os.getenv("LINKEDIN_SCRAPER_EMAIL", ""), os.getenv("LINKEDIN_SCRAPER_PASSWORD", "")


def _hiring_post_queries(job_query: str, location: str) -> list[str]:
    """
    Generate intelligent LinkedIn content-search queries for hiring posts.
    Combines role + action phrases + optional location.
    """
    role = job_query.strip()
    loc  = location.strip() if location.lower() not in ("india", "remote", "anywhere") else "India"

    base = [
        f"we are hiring {role}",
        f"hiring {role} {loc}",
        f"looking for {role}",
        f"job opening {role}",
        f"{role} opening {loc}",
        f"join our team {role}",
        f"opportunity {role} {loc}",
    ]
    # Return top 3 to keep scraping time reasonable
    return base[:3]


class LinkedInDirectScraper(JobSource):
    """
    Full LinkedIn scraper:
    - Waits 3 min for 2FA approval when login is challenged
    - Paginates job search for 75+ jobs per query/location
    - Also scrapes hiring posts from LinkedIn content search
    - Works in guest mode too (falls back gracefully)
    """
    platform = "linkedin"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        email, password = _get_scraper_credentials()
        if not email or not password:
            print("[LinkedInDirect] No scraper credentials — set platform=linkedin_scraper via Accounts")
            return []

        from playwright.async_api import async_playwright

        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with async_playwright() as pw:
            os.makedirs(PROFILE_DIR, exist_ok=True)
            context = await pw.chromium.launch_persistent_context(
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
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 800},
            )
            page = await context.new_page()

            logged_in = await self._login(page, email, password)

            for query in queries:
                for location in locations:
                    # ── 1. Paginated job listings ──────────────────────────────
                    job_batch = await self._scrape_jobs_paginated(
                        page, query, location, seen_links, logged_in
                    )
                    results.extend(job_batch)
                    print(f"[LinkedInDirect] Jobs '{query}'/{location}: {len(job_batch)}")

                    # ── 2. Hiring posts (content search) ───────────────────────
                    for post_q in _hiring_post_queries(query, location):
                        post_batch = await self._scrape_hiring_posts(
                            page, post_q, location, seen_links, logged_in
                        )
                        results.extend(post_batch)
                        if post_batch:
                            print(f"[LinkedInDirect] Posts '{post_q}': {len(post_batch)}")
                        await asyncio.sleep(1.5)

                    await asyncio.sleep(2)

            await context.close()

        total = len(results)
        jobs_count  = sum(1 for r in results if r.platform == "linkedin")
        posts_count = sum(1 for r in results if r.platform == "linkedin_post")
        print(f"[LinkedInDirect] Total: {total} items ({jobs_count} jobs, {posts_count} hiring posts)")
        return results

    # ── Login + 2FA wait ─────────────────────────────────────────────────────

    async def _login(self, page, email: str, password: str) -> bool:
        """
        Log in and wait up to 3 minutes for 2FA/checkpoint approval.
        Returns True if fully logged in, False if falling back to guest mode.
        """
        await page.goto("https://www.linkedin.com/feed/", wait_until="load")
        await asyncio.sleep(2)

        if "login" not in page.url and "authwall" not in page.url:
            print("[LinkedInDirect] Session active - already logged in")
            return True

        print(f"[LinkedInDirect] Logging in as {email}...")
        await page.goto(LOGIN_URL, wait_until="load")
        await asyncio.sleep(2)

        try:
            email_field    = page.locator('input[type="email"]:visible').first
            password_field = page.locator('input[type="password"]:visible').first
            await email_field.wait_for(state="visible", timeout=15000)
            await email_field.fill(email)
            await asyncio.sleep(0.6)
            await password_field.fill(password)
            await asyncio.sleep(0.6)
            await page.locator('button', has_text="Sign in").last.click()
            await asyncio.sleep(5)
        except Exception as e:
            print(f"[LinkedInDirect] Login form error: {e}")
            return False

        url = page.url
        if "login" in url or "authwall" in url:
            print("[LinkedInDirect] Wrong credentials — check linkedin_scraper account")
            return False

        # ── 2FA / checkpoint ────────────────────────────────────────────────
        if "checkpoint" in url or "challenge" in url or "verify" in url:
            return await self._wait_for_2fa(page)

        print("[LinkedInDirect] Logged in successfully")
        return True

    async def _wait_for_2fa(self, page) -> bool:
        """
        Wait up to CHECKPOINT_TIMEOUT seconds for the user to approve LinkedIn
        verification on their phone/email. Polls every POLL_INTERVAL seconds.
        """
        print("=" * 62)
        print("[LinkedInDirect] LinkedIn sent a verification request!")
        print("[LinkedInDirect] Please check your phone/email and approve it.")
        print(f"[LinkedInDirect] Waiting up to {CHECKPOINT_TIMEOUT // 60} minutes...")
        print(f"[LinkedInDirect] Checkpoint URL: {page.url[:80]}")
        print("=" * 62)

        start = time.monotonic()
        while time.monotonic() - start < CHECKPOINT_TIMEOUT:
            await asyncio.sleep(POLL_INTERVAL)
            url = page.url
            elapsed = int(time.monotonic() - start)
            remaining = CHECKPOINT_TIMEOUT - elapsed

            # Try navigating to feed to check if we're now logged in
            try:
                await page.goto("https://www.linkedin.com/feed/", wait_until="load", timeout=10000)
                await asyncio.sleep(2)
                url = page.url
            except Exception:
                pass

            if "checkpoint" not in url and "challenge" not in url and "login" not in url and "authwall" not in url:
                print(f"[LinkedInDirect] Verification approved after {elapsed}s! Full access enabled.")
                return True

            # Go back to checkpoint if we got redirected away
            print(f"[LinkedInDirect] Waiting for approval... {remaining}s remaining")

        print("[LinkedInDirect] 2FA timeout — proceeding in guest mode (30 jobs per query)")
        print("[LinkedInDirect] Tip: Re-run the pipeline within 30 min to retry with fresh session")
        return False

    # ── Paginated job listings ────────────────────────────────────────────────

    async def _scrape_jobs_paginated(
        self,
        page,
        query: str,
        location: str,
        seen_links: set[str],
        logged_in: bool,
    ) -> list[ScrapedJob]:
        jobs: list[ScrapedJob] = []

        for page_num in range(MAX_PAGES):
            start = page_num * JOBS_PER_PAGE
            params = urllib.parse.urlencode({
                "keywords": query,
                "location": location,
                "f_TPR":    "r604800",   # last 7 days (wider window = more results)
                "f_JT":     "F",         # full-time
                "start":    start,
            })
            url = f"{JOBS_BASE}?{params}"

            try:
                await page.goto(url, wait_until="domcontentloaded")
                await asyncio.sleep(4)
            except Exception as e:
                print(f"[LinkedInDirect] Jobs page error p{page_num}: {e}")
                break

            # Scroll to load more jobs (lazy loading)
            for _ in range(3):
                await page.evaluate("window.scrollBy(0, 600)")
                await asyncio.sleep(0.8)

            page_jobs = (
                await self._parse_member_cards(page, location, seen_links)
                if logged_in else
                await self._parse_guest_cards(page, location, seen_links)
            )

            if not page_jobs:
                break   # No more results

            jobs.extend(page_jobs)
            await asyncio.sleep(1.5)

        return jobs

    # ── Hiring post scraping ──────────────────────────────────────────────────

    async def _scrape_hiring_posts(
        self,
        page,
        post_query: str,
        location: str,
        seen_links: set[str],
        logged_in: bool,
    ) -> list[ScrapedJob]:
        """
        Scrape LinkedIn content search for hiring-related posts.
        Returns ScrapedJob objects with platform='linkedin_post'.
        """
        params = urllib.parse.urlencode({
            "keywords": post_query,
            "origin":   "SWITCH_SEARCH_VERTICAL",
            "datePosted": "past-week",
        })
        url = f"{CONTENT_BASE}?{params}"

        try:
            await page.goto(url, wait_until="domcontentloaded")
            await asyncio.sleep(4)
        except Exception as e:
            print(f"[LinkedInDirect] Content search error: {e}")
            return []

        # Check for login wall
        if "authwall" in page.url or "login" in page.url:
            return []   # Content search requires login, skip in guest mode

        posts: list[ScrapedJob] = []

        # Scroll to load posts
        for _ in range(2):
            await page.evaluate("window.scrollBy(0, 500)")
            await asyncio.sleep(0.8)

        # ── Try multiple selector strategies ───────────────────────────────
        # Confirmed working: .feed-shared-update-v2 (4 results), .search-results-container li (23)
        card_selectors = [
            ".feed-shared-update-v2",           # primary: feed-style post cards
            ".search-results-container li",      # secondary: list items in results
            ".reusable-search__result-container",
            ".entity-result",
        ]
        cards = []
        for sel in card_selectors:
            cards = await page.locator(sel).all()
            if len(cards) >= 2:
                break

        for card in cards[:25]:
            try:
                # ── Post link ─────────────────────────────────────────────
                link_el = card.locator(
                    "a[href*='/posts/'], "
                    "a[href*='feed/update'], "
                    "a[href*='/pulse/'], "
                    "a.app-aware-link[href*='activity']"
                ).first
                if await link_el.count() == 0:
                    # Fallback: any linkedin.com link in the card
                    link_el = card.locator("a[href*='linkedin.com/']").first
                if await link_el.count() == 0:
                    continue

                link = (await link_el.get_attribute("href") or "").strip()
                if not link:
                    continue
                if not link.startswith("http"):
                    link = "https://www.linkedin.com" + link
                link = link.split("?")[0]
                if link in seen_links:
                    continue

                # ── Post text ─────────────────────────────────────────────
                text_el = card.locator(
                    ".feed-shared-text, "
                    ".feed-shared-text__text-view, "
                    ".attributed-text-segment-list__content, "
                    ".feed-shared-update-v2__description, "
                    ".update-components-text"
                ).first
                if await text_el.count() > 0:
                    raw_text = (await text_el.inner_text()).strip()
                else:
                    raw_text = (await card.inner_text()).strip()

                title = " ".join(raw_text.split())[:200]
                if not title or len(title) < 5:
                    continue

                # ── Author / company ───────────────────────────────────────
                author_el = card.locator(
                    ".update-components-actor__name, "
                    ".feed-shared-actor__name, "
                    ".update-components-actor__title, "
                    ".artdeco-entity-lockup__title"
                ).first
                company = (await author_el.inner_text()).strip() if await author_el.count() > 0 else "LinkedIn"

                seen_links.add(link)
                posts.append(ScrapedJob(
                    title=title[:200],
                    company=company[:100],
                    description=f"[LinkedIn Hiring Post] {raw_text[:2000]}",
                    link=link,
                    apply_url=link,
                    platform="linkedin_post",
                    location=location,
                ))
            except Exception:
                continue

        return posts

    # ── Card parsers ─────────────────────────────────────────────────────────

    async def _parse_member_cards(self, page, location: str, seen_links: set[str]) -> list[ScrapedJob]:
        """Parse job cards in logged-in LinkedIn member view."""
        jobs: list[ScrapedJob] = []
        for sel in [".jobs-search-results__list-item", ".jobs-search__results-list li",
                    ".scaffold-layout__list li"]:
            cards = await page.locator(sel).all()
            if cards:
                break

        for card in cards:
            try:
                link_el = card.locator(
                    "a.job-card-list__title--link, a.job-card-list__title, a.job-card-container__link"
                ).first
                if await link_el.count() == 0:
                    continue
                link  = self._normalise_link(await link_el.get_attribute("href") or "")
                title = (await link_el.inner_text()).strip()
                if not link or not title or link in seen_links:
                    continue

                company = await self._get_text(card,
                    "a.job-card-container__company-name, "
                    ".job-card-container__primary-description, "
                    ".artdeco-entity-lockup__subtitle")

                loc_text = await self._get_text(card,
                    ".job-card-container__metadata-item, "
                    ".artdeco-entity-lockup__caption") or location

                easy_apply = await self._detect_easy_apply(card)

                seen_links.add(link)
                jobs.append(ScrapedJob(
                    title=title, company=company or "Unknown",
                    description=f"{title} at {company or 'Unknown'} — {loc_text}",
                    link=link, apply_url=link,
                    platform=self.platform, location=loc_text,
                    easy_apply=easy_apply,
                ))
            except Exception:
                continue
        return jobs

    async def _parse_guest_cards(self, page, location: str, seen_links: set[str]) -> list[ScrapedJob]:
        """Parse job cards in LinkedIn guest (non-logged-in) view."""
        jobs: list[ScrapedJob] = []
        for sel in [".jobs-search__results-list li", "li.jobs-search-results__list-item"]:
            cards = await page.locator(sel).all()
            if cards:
                break

        for card in cards:
            try:
                link_el = card.locator(
                    "a.base-card__full-link, a.base-search-card__full-link"
                ).first
                if await link_el.count() == 0:
                    link_el = card.locator('a[href*="/jobs/view/"]').first
                if await link_el.count() == 0:
                    continue

                link = self._normalise_link(await link_el.get_attribute("href") or "")
                if not link or link in seen_links:
                    continue

                title = await self._get_text(card,
                    ".base-search-card__title, h3.base-search-card__title") or ""
                if not title:
                    title = (await link_el.inner_text()).strip()[:120]
                if not title:
                    continue

                company = await self._get_text(card,
                    ".base-search-card__subtitle, h4.base-search-card__subtitle, a.hidden-nested-link") or "Unknown"
                loc_text = await self._get_text(card,
                    ".job-search-card__location, .base-search-card__metadata span") or location

                seen_links.add(link)
                jobs.append(ScrapedJob(
                    title=title, company=company,
                    description=f"{title} at {company} — {loc_text}",
                    link=link, apply_url=link,
                    platform=self.platform, location=loc_text,
                    easy_apply=False,
                ))
            except Exception:
                continue
        return jobs

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _normalise_link(href: str) -> str:
        if not href:
            return ""
        if not href.startswith("http"):
            href = "https://www.linkedin.com" + href
        return href.split("?")[0]

    @staticmethod
    async def _get_text(card, selector: str) -> str:
        try:
            el = card.locator(selector).first
            if await el.count() > 0:
                return (await el.inner_text()).strip()
        except Exception:
            pass
        return ""

    @staticmethod
    async def _detect_easy_apply(card) -> bool:
        try:
            badge = card.locator(
                'li-icon[type="linkedin-bug"], '
                '.job-card-container__apply-method, '
                '.job-card-list__footer-wrapper'
            )
            if await badge.count() > 0:
                if "easy" in (await badge.inner_text()).lower():
                    return True
        except Exception:
            pass
        return False
