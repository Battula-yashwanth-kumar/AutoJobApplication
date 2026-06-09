from urllib.parse import urlencode
from curl_cffi.requests import AsyncSession
from app.scrapers.base import JobSource, ScrapedJob


class FounditScraper(JobSource):
    """foundit.in (formerly Monster India) — uses internal JSON API via curl_cffi."""
    platform    = "foundit"
    SEARCH_PAGE = "https://www.foundit.in/srp/results"
    API_URL     = "https://www.foundit.in/middleware/jobsearch"

    def _search_params(self, query: str, location: str) -> dict:
        params: dict = {
            "query": query.strip(),
            "limit": "20",
        }
        loc = location.strip().lower()
        if loc in ("india", "remote", "work from home", ""):
            params["workType"] = "3"
        else:
            params["locations"] = location.strip()
        return params

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with AsyncSession(impersonate="chrome120") as session:
            # Prime the session with a page visit to get cookies
            try:
                await session.get(
                    f"{self.SEARCH_PAGE}?query=software+developer",
                    timeout=15,
                    headers={"Accept": "text/html,application/xhtml+xml,*/*"},
                )
            except Exception:
                pass

            for query in queries:
                for location in locations:
                    params = self._search_params(query, location)
                    url    = f"{self.API_URL}?{urlencode(params)}"
                    print(f"[Foundit] Scraping: {url}")

                    try:
                        resp = await session.get(
                            url,
                            timeout=20,
                            headers={
                                "Accept":             "application/json, text/plain, */*",
                                "Referer":            f"{self.SEARCH_PAGE}?{urlencode(params)}",
                                "X-Requested-With":   "XMLHttpRequest",
                            },
                        )
                        resp.raise_for_status()
                        data = resp.json()
                    except Exception as e:
                        print(f"[Foundit] Request failed: {e}")
                        continue

                    jobs = data.get("jobSearchResponse", {}).get("data", [])
                    if not jobs:
                        print(f"[Foundit] No jobs for '{query}' in '{location}'")
                        continue

                    for job in jobs:
                        try:
                            title   = (job.get("title") or "").strip()
                            company = (job.get("companyName") or "Unknown").strip()
                            if not title:
                                continue

                            # Canonical job URL
                            jd_path = job.get("seoJdUrl") or job.get("jdUrl") or ""
                            link = (
                                f"https://www.foundit.in{jd_path}"
                                if jd_path.startswith("/")
                                else jd_path
                            )
                            if not link or link in seen_links:
                                continue

                            apply_url    = job.get("applyUrl") or link
                            job_location = (job.get("locations") or location).strip()
                            exp          = (job.get("exp") or "").strip()
                            skills       = (job.get("skills") or "").strip()

                            description = f"{title} at {company} in {job_location}."
                            if exp:
                                description += f" | Experience: {exp}"
                            if skills:
                                description += f" | Skills: {skills}"

                            # Salary
                            min_sal = job.get("minimumSalary", 0)
                            max_sal = job.get("maximumSalary", 0)
                            salary  = None
                            if max_sal and not job.get("jobSalaryConfidential"):
                                currency = job.get("currencyCode", "INR")
                                salary   = f"{min_sal}-{max_sal} {currency}"

                            seen_links.add(link)
                            results.append(ScrapedJob(
                                title=title,
                                company=company,
                                description=description[:3000],
                                link=link,
                                apply_url=apply_url,
                                platform=self.platform,
                                location=job_location,
                                salary=salary,
                            ))

                        except Exception:
                            continue

        print(f"[Foundit] Total: {len(results)} unique jobs")
        return results
