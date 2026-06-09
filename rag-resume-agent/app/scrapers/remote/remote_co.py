import httpx
from bs4 import BeautifulSoup
from app.scrapers.base import JobSource, ScrapedJob


class RemoteCo(JobSource):
    platform = "remote_co"
    SEARCH_URL = "https://remote.co/remote-jobs/search/"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            )
        }

        async with httpx.AsyncClient(headers=headers, timeout=20, follow_redirects=True) as client:
            for query in queries:
                try:
                    resp = await client.get(
                        self.SEARCH_URL,
                        params={"search_keywords": query}
                    )
                    resp.raise_for_status()
                except Exception as e:
                    print(f"[Remote.co] Fetch failed for '{query}': {e}")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Remote.co uses a <ul class="job_listings"> → <li class="job_listing"> structure
                job_cards = (
                    soup.select("li.job_listing") or
                    soup.select(".job_listings li") or
                    soup.select("article.job_listing") or
                    soup.select(".jobs .job")
                )

                if not job_cards:
                    print(f"[Remote.co] No cards found for '{query}' — check selectors")
                    continue

                for card in job_cards:
                    try:
                        # Title + link
                        link_el = (
                            card.select_one("h3 a") or
                            card.select_one("h2 a") or
                            card.select_one(".position a") or
                            card.select_one("a.job_listing-title")
                        )
                        if not link_el:
                            continue
                        title = link_el.get_text(strip=True)
                        link  = link_el.get("href", "")
                        if not link or link in seen_links:
                            continue

                        # Company
                        company_el = (
                            card.select_one(".company strong") or
                            card.select_one(".company") or
                            card.select_one("span.company")
                        )
                        company = company_el.get_text(strip=True) if company_el else "Unknown"

                        # Description — Remote.co often shows only title on list page;
                        # we use title + company as description and let match_job score it
                        desc_el = card.select_one(".job-description, p, .summary")
                        description = (
                            desc_el.get_text(strip=True)
                            if desc_el
                            else f"{title} at {company} — remote position"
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

        print(f"[Remote.co] Found {len(results)} relevant jobs")
        return results
