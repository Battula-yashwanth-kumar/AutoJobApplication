import re
from curl_cffi.requests import AsyncSession
from bs4 import BeautifulSoup
from app.scrapers.base import JobSource, ScrapedJob

_TECH_TERMS = {
    "software", "developer", "engineer", "python", "java", "react", "node",
    "data", "backend", "frontend", "fullstack", "full stack", "devops", "cloud",
    "mobile", "android", "ios", "machine learning", "ai", "ml", "api",
    "database", "sql", "mongodb", "aws", "azure", "gcp", "tech",
}

_CATEGORY_URLS = [
    "https://apna.co/jobs/it-software-jobs",
    "https://apna.co/jobs/software-developer-jobs",
]


class ApnaScraper(JobSource):
    platform = "apna"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with AsyncSession(impersonate="chrome120") as session:
            for url in _CATEGORY_URLS:
                print(f"[Apna] Scraping: {url}")
                try:
                    resp = await session.get(url, timeout=20)
                    resp.raise_for_status()
                except Exception as e:
                    print(f"[Apna] Fetch failed: {e}")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Each job is an <a href="/job/..."> wrapping a div[data-testid="job-card"]
                for anchor in soup.find_all("a", href=re.compile(r"^/job/")):
                    try:
                        href = anchor.get("href", "")
                        link = f"https://apna.co{href}"
                        if link in seen_links:
                            continue

                        card = anchor.find("div", {"data-testid": "job-card"})
                        if not card:
                            continue

                        title_el = card.find("h2", {"data-testid": "job-title"})
                        title = title_el.get_text(strip=True) if title_el else ""
                        if not title:
                            continue

                        # Tech filter
                        searchable = title.lower()
                        tags_el = card.find(attrs={"data-testid": "job-tags-info"})
                        if tags_el:
                            searchable += " " + tags_el.get_text(strip=True).lower()
                        if not any(term in searchable for term in _TECH_TERMS):
                            continue

                        company_el = card.find(attrs={"data-testid": "company-title"})
                        company = company_el.get_text(strip=True) if company_el else "Unknown"

                        loc_el = card.find(attrs={"data-testid": "job-location"})
                        location = loc_el.get_text(strip=True) if loc_el else "India"

                        sal_el = card.find(attrs={"data-testid": "job-salary"})
                        salary = sal_el.get_text(strip=True) if sal_el else None

                        tags_text = tags_el.get_text(strip=True) if tags_el else ""
                        description = f"{title} at {company} in {location}."
                        if tags_text:
                            description += f" | {tags_text}"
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
                            location=location,
                            salary=salary,
                        ))
                    except Exception:
                        continue

        print(f"[Apna] Total: {len(results)} unique jobs")
        return results
