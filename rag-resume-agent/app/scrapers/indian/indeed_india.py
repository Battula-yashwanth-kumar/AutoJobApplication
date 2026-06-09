import re
from urllib.parse import urlencode
from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from app.scrapers.base import JobSource, ScrapedJob


class IndeedIndiaScraper(JobSource):
    platform   = "indeed"
    SEARCH_URL = "https://in.indeed.com/jobs"

    def _build_url(self, query: str, location: str) -> str:
        params = {
            "q":    query.strip(),
            "l":    location.strip() if location.lower() != "remote" else "work from home",
            "sort": "date",
        }
        return f"{self.SEARCH_URL}?{urlencode(params)}"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with AsyncSession(impersonate="chrome120") as session:
            for query in queries:
                for location in locations:
                    url = self._build_url(query, location)
                    print(f"[Indeed] Scraping: {url}")

                    try:
                        resp = await session.get(
                            url,
                            timeout=20,
                            headers={
                                "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                                "Accept-Language": "en-IN,en;q=0.9",
                                "Accept-Encoding": "gzip, deflate, br",
                                "Referer":         "https://in.indeed.com/",
                            },
                        )
                    except Exception as e:
                        print(f"[Indeed] Request failed: {e}")
                        continue

                    if resp.status_code != 200 or "Just a moment" in resp.text:
                        print(f"[Indeed] Blocked or bad status {resp.status_code}")
                        continue

                    soup  = BeautifulSoup(resp.text, "html.parser")
                    cards = soup.select("div.job_seen_beacon, div.resultContent")

                    if not cards:
                        print(f"[Indeed] No cards for '{query}' in '{location}'")
                        continue

                    for card in cards:
                        try:
                            # ── Title + job key ───────────────────────────────
                            title_el = (
                                card.select_one("h2.jobTitle a") or
                                card.select_one("h2[class*='jobTitle'] a") or
                                card.select_one("a.jcs-JobTitle")
                            )
                            if not title_el:
                                continue

                            title = title_el.get_text(strip=True).split("\n")[0]

                            # Extract job key for canonical URL
                            href = title_el.get("href", "")
                            if href.startswith("/"):
                                href = f"https://in.indeed.com{href}"
                            jk_match = re.search(r"jk=([a-f0-9]+)", href)
                            link = (
                                f"https://in.indeed.com/viewjob?jk={jk_match.group(1)}"
                                if jk_match else href
                            )
                            if not link or link in seen_links:
                                continue

                            # ── Company ───────────────────────────────────────
                            company_el = (
                                card.select_one("span.companyName") or
                                card.select_one("span[class*='companyName']") or
                                card.select_one("[data-testid='company-name']")
                            )
                            company = company_el.get_text(strip=True) if company_el else "Unknown"

                            # ── Location ──────────────────────────────────────
                            loc_el = (
                                card.select_one("div.companyLocation") or
                                card.select_one("div[class*='companyLocation']") or
                                card.select_one("[data-testid='job-location']")
                            )
                            job_location = loc_el.get_text(strip=True) if loc_el else location

                            # ── Description snippet ───────────────────────────
                            desc_el = (
                                card.select_one("div.job-snippet") or
                                card.select_one("ul.job-snippet") or
                                card.select_one("div[class*='jobSnippet']")
                            )
                            description = (
                                desc_el.get_text(" ", strip=True)
                                if desc_el
                                else f"{title} at {company} in {job_location}"
                            )

                            # ── Salary ────────────────────────────────────────
                            salary_el = card.select_one(
                                "div[class*='salary'], span[class*='salary']"
                            )
                            salary = salary_el.get_text(strip=True) if salary_el else None
                            if salary:
                                description += f" | Salary: {salary}"

                            seen_links.add(link)
                            results.append(ScrapedJob(
                                title=title,
                                company=company,
                                description=description[:3000],
                                link=link,
                                apply_url=link,
                                platform=self.platform,
                                location=job_location,
                                salary=salary,
                            ))

                        except Exception:
                            continue

        print(f"[Indeed] Total: {len(results)} unique jobs")
        return results
