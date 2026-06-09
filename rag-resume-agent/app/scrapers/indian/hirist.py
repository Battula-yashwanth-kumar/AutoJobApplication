import re
from urllib.parse import urlencode
from playwright.async_api import async_playwright
from app.scrapers.base import JobSource, ScrapedJob

_STEALTH = (
    "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    "window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };"
    "delete navigator.__proto__.webdriver;"
)


def _query_to_slug(query: str) -> str:
    return re.sub(r"\s+", "-", query.strip().lower())


class HiristScraper(JobSource):
    """hirist.tech — India's tech job portal, SSR page parsed via Playwright."""
    platform = "hirist"
    BASE_URL  = "https://www.hirist.tech"

    def _build_url(self, query: str, location: str) -> str:
        slug = _query_to_slug(query)
        loc  = "" if location.lower() in ("india", "remote", "work from home") else location
        return f"{self.BASE_URL}/search/{slug}?loc={loc}"

    async def _parse_page(self, page, location: str) -> list[ScrapedJob]:
        results: list[ScrapedJob] = []

        # All job links follow /j/ pattern — anchor text contains full card data
        job_links = await page.locator('a[href*="/j/"]').all()
        if not job_links:
            return []

        for link_el in job_links[:25]:
            try:
                href = (await link_el.get_attribute("href") or "").strip()
                if not href or href in ("#", "/"):
                    continue
                if not href.startswith("http"):
                    href = f"{self.BASE_URL}{href}"
                # Drop ref params
                href = href.split("?")[0]

                raw = (await link_el.inner_text()).strip()
                parts = [p.strip() for p in raw.split("\n\n") if p.strip()]
                if not parts:
                    continue

                # ── Parse title line: "Company - Job Title - Tech Stack" ──────
                title_line = parts[0]
                segments   = [s.strip() for s in title_line.split(" - ")]
                if len(segments) >= 3:
                    company    = segments[0]
                    tech_stack = segments[-1]
                    job_title  = " - ".join(segments[1:-1])
                elif len(segments) == 2:
                    company   = segments[0]
                    job_title = segments[1]
                    tech_stack = ""
                else:
                    job_title  = title_line
                    company    = "Unknown"
                    tech_stack = ""

                if not job_title:
                    continue

                # ── Experience ────────────────────────────────────────────────
                exp_text = ""
                if len(parts) > 1 and re.match(r"\d", parts[1]):
                    exp_text = parts[1]

                # ── Location ──────────────────────────────────────────────────
                job_location = location
                for part in parts[2:]:
                    if not re.match(r"\d|Posted", part) and len(part) < 80:
                        job_location = part
                        break

                # ── Skills (from parts after "Posted ...") ────────────────────
                skills: list[str] = []
                in_skills = False
                for part in parts:
                    if part.startswith("Posted") or part.startswith("Today"):
                        in_skills = True
                        continue
                    if in_skills and len(part) < 40:
                        skills.append(part)

                # ── Build description ─────────────────────────────────────────
                description = f"{job_title} at {company} in {job_location}."
                if exp_text:
                    description += f" | Experience: {exp_text}"
                if tech_stack:
                    description += f" | Stack: {tech_stack}"
                if skills:
                    description += f" | Skills: {', '.join(skills[:8])}"

                results.append(ScrapedJob(
                    title=job_title,
                    company=company,
                    description=description[:3000],
                    link=href,
                    apply_url=href,
                    platform=self.platform,
                    location=job_location,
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
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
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
                    print(f"[Hirist] Scraping: {url}")
                    try:
                        await page.goto(url, timeout=30000, wait_until="domcontentloaded")
                        await page.wait_for_timeout(3000)
                    except Exception as e:
                        print(f"[Hirist] Navigation failed: {e}")
                        continue

                    # Wait for at least one job link to appear
                    try:
                        await page.wait_for_selector('a[href*="/j/"]', timeout=10000)
                    except Exception:
                        print(f"[Hirist] No job links loaded for '{query}'")
                        continue

                    page_jobs = await self._parse_page(page, location)
                    for job in page_jobs:
                        if job.link not in seen_links:
                            seen_links.add(job.link)
                            results.append(job)

                    await page.wait_for_timeout(1000)

            await browser.close()

        print(f"[Hirist] Total: {len(results)} unique jobs")
        return results
