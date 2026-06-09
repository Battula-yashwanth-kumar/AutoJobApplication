import os
from app.scrapers.base import JobSource, ScrapedJob


class FlexJobsScraper(JobSource):
    platform   = "flexjobs"
    LOGIN_URL  = "https://www.flexjobs.com/login"
    SEARCH_URL = "https://www.flexjobs.com/search"

    def _has_credentials(self) -> bool:
        return bool(
            os.getenv("FLEXJOBS_EMAIL") and
            os.getenv("FLEXJOBS_PASSWORD")
        )

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        if not self._has_credentials():
            print("[FlexJobs] Skipped — FLEXJOBS_EMAIL / FLEXJOBS_PASSWORD not set in .env")
            return []

        from playwright.async_api import async_playwright
        from app.linkedin.browser import random_delay, human_type

        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                )
            )
            page = await context.new_page()

            # ── Login ────────────────────────────────────────────────────
            try:
                await page.goto(self.LOGIN_URL)
                await random_delay(2, 3)
                await human_type(page, "#flexjobs_username", os.getenv("FLEXJOBS_EMAIL"))
                await random_delay(0.5, 1.0)
                await human_type(page, "#flexjobs_password", os.getenv("FLEXJOBS_PASSWORD"))
                await random_delay(0.5, 1.0)
                await page.click('button[type="submit"], input[type="submit"]')
                await page.wait_for_load_state("networkidle")
                await random_delay(2, 4)

                if "login" in page.url:
                    print("[FlexJobs] Login failed — check credentials")
                    await browser.close()
                    return []
                print("[FlexJobs] Logged in")
            except Exception as e:
                print(f"[FlexJobs] Login error: {e}")
                await browser.close()
                return []

            # ── Search per query ─────────────────────────────────────────
            for query in queries:
                try:
                    await page.goto(
                        self.SEARCH_URL,
                        timeout=30000
                    )
                    await random_delay(1, 2)

                    # Fill search box
                    search_box = page.locator('input[name="search"], input[placeholder*="Search"]').first
                    await search_box.fill("")
                    await human_type(page, 'input[name="search"]', query)
                    await page.keyboard.press("Enter")
                    await page.wait_for_load_state("networkidle")
                    await random_delay(2, 3)

                    # Parse results
                    job_cards = await page.locator(".job-item, li.job, .job_result").all()
                    if not job_cards:
                        print(f"[FlexJobs] No results for '{query}'")
                        continue

                    for card in job_cards[:15]:
                        try:
                            title_el = card.locator("h3 a, h2 a, .job-name a").first
                            if not await title_el.is_visible():
                                continue
                            title = (await title_el.inner_text()).strip()
                            link  = await title_el.get_attribute("href") or ""
                            if not link.startswith("http"):
                                link = f"https://www.flexjobs.com{link}"
                            if link in seen_links:
                                continue

                            company_el  = card.locator(".company-name, .job-company").first
                            company     = (
                                (await company_el.inner_text()).strip()
                                if await company_el.is_visible()
                                else "Unknown"
                            )
                            desc_el     = card.locator("p, .job-description, .description").first
                            description = (
                                (await desc_el.inner_text()).strip()
                                if await desc_el.is_visible()
                                else f"{title} at {company}"
                            )

                            seen_links.add(link)
                            results.append(ScrapedJob(
                                title=title,
                                company=company,
                                description=description[:3000],
                                link=link,
                                apply_url=link,
                                platform=self.platform,
                                location="Remote",
                            ))
                        except Exception:
                            continue

                except Exception as e:
                    print(f"[FlexJobs] Search error for '{query}': {e}")
                    continue

            await browser.close()

        print(f"[FlexJobs] Found {len(results)} jobs")
        return results
