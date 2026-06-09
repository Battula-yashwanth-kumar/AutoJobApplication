import re
from playwright.async_api import async_playwright, Page
from app.scrapers.base import JobSource, ScrapedJob

_STEALTH = (
    "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    "window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };"
    "delete navigator.__proto__.webdriver;"
)


class ShineScraper(JobSource):
    platform = "shine"

    def _build_url(self, query: str, location: str) -> str:
        q_slug = re.sub(r"\s+", "-", query.strip().lower())
        l_slug = re.sub(r"\s+", "-", location.strip().lower())
        if l_slug in ("india", "remote", "work-from-home"):
            return f"https://www.shine.com/job-search/{q_slug}-jobs/"
        return f"https://www.shine.com/job-search/{q_slug}-jobs-in-{l_slug}/"

    async def _parse_cards(self, page: Page, location: str) -> list[ScrapedJob]:
        results: list[ScrapedJob] = []

        try:
            await page.wait_for_selector("div[data-card-index]", timeout=12000)
        except Exception:
            print("[Shine] Job cards did not load")
            return []

        cards = await page.locator("div[data-card-index]").all()

        for card in cards[:20]:
            try:
                # Title + link (from schema.org itemprop or h3 a)
                title_el = card.locator('h3[itemprop="name"] a, h3 a').first
                if await title_el.count() == 0:
                    continue
                title = (await title_el.inner_text()).strip()
                href  = (await title_el.get_attribute("href") or "").strip()
                if not href:
                    # Fallback: meta itemprop="url"
                    meta = card.locator('meta[itemprop="url"]').first
                    href = (await meta.get_attribute("content") or "").strip() if await meta.count() > 0 else ""
                if not href:
                    continue
                if not href.startswith("http"):
                    href = f"https://www.shine.com{href}"

                # Company
                company_el = card.locator('[class*="TitleName"]').first
                company = (
                    (await company_el.inner_text()).strip()
                    if await company_el.count() > 0
                    else "Unknown"
                )

                # Experience + Salary (both share CenterListExp class)
                exp_sal_els = await card.locator('[class*="CenterListExp"]').all_inner_texts()
                exp_text = exp_sal_els[0].strip() if len(exp_sal_els) > 0 else ""
                sal_text = exp_sal_els[1].strip() if len(exp_sal_els) > 1 else ""

                # Location
                loc_el = card.locator('[class*="CenterListLoc"] span').first
                job_location = (
                    (await loc_el.inner_text()).strip()
                    if await loc_el.count() > 0
                    else location
                )

                description = f"{title} at {company} in {job_location}."
                if exp_text:
                    description += f" | Experience: {exp_text}"
                if sal_text:
                    description += f" | Salary: {sal_text}"

                results.append(ScrapedJob(
                    title=title,
                    company=company,
                    description=description[:3000],
                    link=href,
                    apply_url=href,
                    platform=self.platform,
                    location=job_location,
                    salary=sal_text or None,
                ))
            except Exception:
                continue

        return results

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                channel="chrome",
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-features=IsolateOrigins,site-per-process",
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
                "**/*.{png,jpg,jpeg,gif,svg,ico,woff,woff2,ttf,webp}",
                lambda route: route.abort(),
            )
            page = await ctx.new_page()

            for query in queries:
                for location in locations:
                    url = self._build_url(query, location)
                    print(f"[Shine] Scraping: {url}")
                    try:
                        await page.goto(url, timeout=30000, wait_until="domcontentloaded")
                        await page.wait_for_timeout(2000)
                    except Exception as e:
                        print(f"[Shine] Navigation failed: {e}")
                        continue

                    page_jobs = await self._parse_cards(page, location)
                    for job in page_jobs:
                        if job.link not in seen_links:
                            seen_links.add(job.link)
                            results.append(job)

                    await page.wait_for_timeout(2000)

            await browser.close()

        print(f"[Shine] Total: {len(results)} unique jobs")
        return results
