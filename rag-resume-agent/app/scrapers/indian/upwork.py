import httpx
from urllib.parse import urlencode
from bs4 import BeautifulSoup
from app.scrapers.base import JobSource, ScrapedJob


class UpworkScraper(JobSource):
    """
    Upwork — freelance project listings.
    NOTIFY ONLY: listings are scraped and shown in dashboard,
    but auto-apply is skipped (requires crafting individual proposals).
    """
    platform   = "upwork"
    SEARCH_URL = "https://www.upwork.com/search/jobs/"

    def _build_url(self, query: str) -> str:
        params = {
            "q":    query.strip(),
            "sort": "recency",
        }
        return f"{self.SEARCH_URL}?{urlencode(params)}"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        # Upwork serves job listings as JSON embedded in the page.
        # We use httpx with a browser-like header set.
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            "Accept":          "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer":         "https://www.upwork.com/",
        }

        # Upwork also exposes an RSS feed per search
        # https://www.upwork.com/ab/feed/jobs/rss?q={query}&sort=recency
        RSS_URL = "https://www.upwork.com/ab/feed/jobs/rss"

        async with httpx.AsyncClient(headers=headers, timeout=20,
                                      follow_redirects=True) as client:
            for query in queries:
                try:
                    rss_url  = f"{RSS_URL}?{urlencode({'q': query, 'sort': 'recency'})}"
                    print(f"[Upwork] Fetching RSS: {rss_url}")
                    resp     = await client.get(rss_url)
                    resp.raise_for_status()

                    import xml.etree.ElementTree as ET
                    root  = ET.fromstring(resp.text)
                    items = root.findall(".//item")

                    for item in items[:15]:
                        try:
                            title_el   = item.find("title")
                            link_el    = item.find("link")
                            desc_el    = item.find("description")
                            pub_el     = item.find("pubDate")

                            title = title_el.text.strip()  if title_el  and title_el.text  else ""
                            link  = link_el.text.strip()   if link_el   and link_el.text   else ""
                            desc  = desc_el.text.strip()   if desc_el   and desc_el.text   else ""

                            if not title or not link or link in seen_links:
                                continue

                            # Strip HTML from description
                            soup_desc   = BeautifulSoup(desc, "html.parser")
                            clean_desc  = soup_desc.get_text(" ", strip=True)

                            # Extract budget/hourly rate from description
                            salary = None
                            import re
                            budget_match = re.search(
                                r"(budget|hourly rate|fixed price)[:\s]+([^\n<]+)",
                                clean_desc, re.IGNORECASE
                            )
                            if budget_match:
                                salary = budget_match.group(2).strip()[:50]

                            seen_links.add(link)
                            results.append(ScrapedJob(
                                title=title,
                                company="Upwork Client",
                                description=clean_desc[:3000],
                                link=link,
                                apply_url=link,
                                platform=self.platform,
                                location="Remote",
                                salary=salary,
                                easy_apply=False,   # never auto-apply on Upwork
                            ))

                        except Exception:
                            continue

                except Exception as e:
                    print(f"[Upwork] RSS fetch failed for '{query}': {e}")
                    # Fallback: skip rather than crash
                    continue

        print(f"[Upwork] Total: {len(results)} jobs (notify only)")
        return results
