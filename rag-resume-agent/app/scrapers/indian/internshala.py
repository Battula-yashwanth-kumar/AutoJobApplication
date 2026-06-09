import re
from playwright.async_api import async_playwright, Page
from app.scrapers.base import JobSource, ScrapedJob
from app.linkedin.browser import random_delay


class IntershalaScraper(JobSource):
    platform   = "internshala"
    JOBS_URL   = "https://internshala.com/jobs"
    INTERN_URL = "https://internshala.com/internships"

    def _build_jobs_url(self, query: str, location: str) -> str:
        """
        Internshala URL format:
          https://internshala.com/jobs/python-developer-jobs-in-bangalore/
          https://internshala.com/jobs/python-developer/   (no location)
        """
        q_slug = re.sub(r"\s+", "-", query.strip().lower())
        l_slug = re.sub(r"\s+", "-", location.strip().lower())

        if l_slug in ("india", "remote", "work-from-home"):
            # Use work-from-home filter for remote
            if l_slug in ("remote", "work-from-home"):
                return f"https://internshala.com/jobs/work-from-home,{q_slug}-jobs/"
            return f"https://internshala.com/jobs/{q_slug}/"
        return f"https://internshala.com/jobs/{q_slug}-jobs-in-{l_slug}/"

    async def _parse_job_cards(self, page: Page, location: str) -> list[ScrapedJob]:
        results: list[ScrapedJob] = []

        try:
            await page.wait_for_selector(
                '.individual_internship, .job-internship-card, '
                '[class*="internship_meta"], .internship-heading-container',
                timeout=12000
            )
        except Exception:
            print("[Internshala] Cards did not load")
            return []

        cards = await page.locator(
            '.individual_internship, .job-internship-card'
        ).all()

        for card in cards[:20]:
            try:
                # ── Title + Link ──────────────────────────────────────────
                title_el = card.locator(
                    '.profile a, .job-internship-name a, '
                    'h3 a, [class*="job_title"] a, '
                    'a.job-title-href'
                ).first
                if not await title_el.is_visible():
                    continue
                title = (await title_el.inner_text()).strip()
                href  = await title_el.get_attribute("href") or ""
                if href and not href.startswith("http"):
                    href = f"https://internshala.com{href}"
                if not href:
                    continue

                # ── Company ───────────────────────────────────────────────
                company_el = card.locator(
                    '.company-name, a.link_display_like_link, '
                    '[class*="company_name"] a, span.company'
                ).first
                company = (
                    (await company_el.inner_text()).strip()
                    if await company_el.is_visible()
                    else "Unknown"
                )

                # ── Location ──────────────────────────────────────────────
                loc_el      = card.locator(
                    '.location_link, [class*="location"], '
                    'span.location, a.location'
                ).first
                job_location = (
                    (await loc_el.inner_text()).strip()
                    if await loc_el.is_visible()
                    else location
                )

                # ── Stipend / Salary ──────────────────────────────────────
                stipend_el = card.locator(
                    '.stipend, [class*="stipend"], '
                    '.salary, [class*="salary"]'
                ).first
                stipend = (
                    (await stipend_el.inner_text()).strip()
                    if await stipend_el.is_visible()
                    else ""
                )

                # ── Duration / Type ───────────────────────────────────────
                duration_el = card.locator(
                    '.internship_other_details_container span, '
                    '[class*="duration"], .other_detail_item'
                ).first
                duration = (
                    (await duration_el.inner_text()).strip()
                    if await duration_el.is_visible()
                    else ""
                )

                # ── Skills ────────────────────────────────────────────────
                skill_tags = await card.locator(
                    '.round_tabs, .skill_tag, [class*="skill"]'
                ).all()
                skills = " ".join([
                    (await t.inner_text()).strip()
                    for t in skill_tags
                    if await t.is_visible()
                ])

                # Build description from all available signals
                description = f"{title} at {company} in {job_location}."
                if stipend:
                    description += f" Stipend/Salary: {stipend}."
                if duration:
                    description += f" Duration: {duration}."
                if skills:
                    description += f" Skills required: {skills}."

                results.append(ScrapedJob(
                    title=title,
                    company=company,
                    description=description[:3000],
                    link=href,
                    apply_url=href,
                    platform=self.platform,
                    location=job_location,
                    salary=stipend or None,
                ))

            except Exception:
                continue

        return results

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"]
            )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 800}
            )
            await context.route(
                "**/*.{png,jpg,jpeg,gif,svg,woff,woff2}",
                lambda route: route.abort()
            )
            page = await context.new_page()

            for query in queries:
                for location in locations:
                    # Scrape jobs listing
                    url = self._build_jobs_url(query, location)
                    print(f"[Internshala] Scraping: {url}")
                    try:
                        await page.goto(url, timeout=30000)
                        await random_delay(2, 4)

                        # Dismiss login popup if appears
                        try:
                            close_btn = page.locator(
                                '#close_popup, .close-btn, '
                                'button:has-text("✕"), [aria-label="close"]'
                            ).first
                            if await close_btn.is_visible():
                                await close_btn.click()
                                await random_delay(0.5, 1)
                        except Exception:
                            pass

                        page_jobs = await self._parse_job_cards(page, location)
                        for job in page_jobs:
                            if job.link not in seen_links:
                                seen_links.add(job.link)
                                results.append(job)

                    except Exception as e:
                        print(f"[Internshala] Failed: {e}")

                    await random_delay(3, 5)

            await browser.close()

        print(f"[Internshala] Total: {len(results)} unique jobs")
        return results
