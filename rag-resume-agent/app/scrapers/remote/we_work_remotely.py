import httpx
import xml.etree.ElementTree as ET
from app.scrapers.base import JobSource, ScrapedJob


class WeWorkRemotelyScraper(JobSource):
    platform = "weworkremotely"

    RSS_FEEDS = [
        "https://weworkremotely.com/categories/remote-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
        "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
    ]

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:     list[ScrapedJob] = []
        query_words: set[str]         = {word for q in queries for word in q.lower().split()}
        seen_links:  set[str]         = set()

        async with httpx.AsyncClient(timeout=15) as client:
            for feed_url in self.RSS_FEEDS:
                try:
                    resp = await client.get(feed_url)
                    resp.raise_for_status()
                except Exception as e:
                    print(f"[WWR] Failed to fetch {feed_url}: {e}")
                    continue

                try:
                    root = ET.fromstring(resp.text)
                except ET.ParseError as e:
                    print(f"[WWR] XML parse error: {e}")
                    continue

                ns = {"content": "http://purl.org/rss/1.0/modules/content/"}

                for item in root.iter("item"):
                    title_el   = item.find("title")
                    link_el    = item.find("link")
                    desc_el    = item.find("description")
                    content_el = item.find("content:encoded", ns)

                    title = title_el.text.strip()   if title_el   is not None and title_el.text   else ""
                    link  = link_el.text.strip()    if link_el    is not None and link_el.text    else ""
                    desc  = (
                        (content_el.text if content_el is not None else None)
                        or (desc_el.text if desc_el is not None else None)
                        or ""
                    )

                    # WWR title format: "Company: Job Title — Location"
                    company = ""
                    if ":" in title:
                        parts   = title.split(":", 1)
                        company = parts[0].strip()
                        title   = parts[1].strip() if len(parts) > 1 else title

                    if not title or not link or link in seen_links:
                        continue

                    searchable = f"{title} {desc}".lower()
                    if not any(word in searchable for word in query_words):
                        continue

                    seen_links.add(link)
                    # Strip HTML from description
                    clean_desc = _strip_html(desc)

                    results.append(ScrapedJob(
                        title=title,
                        company=company or "Unknown",
                        description=clean_desc[:3000],
                        link=link,
                        apply_url=link,
                        platform=self.platform,
                        location="Remote",
                    ))

        print(f"[WeWorkRemotely] Found {len(results)} relevant jobs")
        return results


def _strip_html(html: str) -> str:
    """Remove HTML tags from a string."""
    import re
    return re.sub(r"<[^>]+>", " ", html).strip()
