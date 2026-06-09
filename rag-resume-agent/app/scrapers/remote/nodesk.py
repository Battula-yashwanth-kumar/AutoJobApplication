import httpx
from bs4 import BeautifulSoup
from app.scrapers.base import JobSource, ScrapedJob

# NoDesk is a curated remote-job board organised by category, not searchable.
# We pull from the categories most relevant to software engineering.
_CATEGORIES = [
    "https://nodesk.co/remote-jobs/engineering/",
    "https://nodesk.co/remote-jobs/developer/",
]


class NoDeskScraper(JobSource):
    platform = "nodesk"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:     list[ScrapedJob] = []
        seen_links:  set[str]         = set()
        query_words: set[str]         = {word for q in queries for word in q.lower().split()}
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }

        async with httpx.AsyncClient(headers=headers, timeout=20, follow_redirects=True) as client:
            for category_url in _CATEGORIES:
                try:
                    resp = await client.get(category_url)
                    resp.raise_for_status()
                except Exception as e:
                    print(f"[NoDesk] Fetch failed for {category_url}: {e}")
                    continue

                soup  = BeautifulSoup(resp.text, "html.parser")
                cards = soup.select("li.pa3")

                if not cards:
                    print(f"[NoDesk] No cards found at {category_url}")
                    continue

                print(f"[NoDesk] {category_url}: {len(cards)} cards")

                for card in cards:
                    try:
                        # Title + link
                        title_el = card.select_one("h2 a")
                        if not title_el:
                            continue
                        title = title_el.get_text(strip=True)
                        href  = title_el.get("href", "")
                        if not href:
                            continue
                        if not href.startswith("http"):
                            href = f"https://nodesk.co{href}"
                        if href in seen_links:
                            continue

                        # Company
                        company_el = card.select_one("h3 a")
                        company    = company_el.get_text(strip=True) if company_el else "Unknown"

                        # Tags / skills
                        tag_els = card.select("ul.list li a, ul.list li span")
                        tags    = " ".join(t.get_text(strip=True) for t in tag_els if t.get_text(strip=True))

                        # Description
                        description = f"{title} at {company} — remote position."
                        if tags:
                            description += f" Tags: {tags}"

                        # Relevance filter
                        searchable = f"{title} {description}".lower()
                        if not any(word in searchable for word in query_words):
                            continue

                        seen_links.add(href)
                        results.append(ScrapedJob(
                            title=title,
                            company=company,
                            description=description[:3000],
                            link=href,
                            apply_url=href,
                            platform=self.platform,
                            location="Remote",
                        ))
                    except Exception:
                        continue

        print(f"[NoDesk] Found {len(results)} relevant jobs")
        return results
