import httpx
from bs4 import BeautifulSoup
from app.scrapers.base import JobSource, ScrapedJob


class ToptalScraper(JobSource):
    """
    Toptal — high-paying freelance/contract roles.
    NOTIFY ONLY: listings are scraped and shown in dashboard,
    but auto-apply is skipped (Toptal requires a vetting process).
    """
    platform   = "toptal"
    JOBS_URL   = "https://www.toptal.com/talent/apply/developer-jobs-location"

    # Toptal also posts jobs at:
    BLOG_JOBS_URL = "https://www.toptal.com/developers/blog"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        query_terms: set[str]        = {q.lower() for q in queries}
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            )
        }

        async with httpx.AsyncClient(headers=headers, timeout=20,
                                      follow_redirects=True) as client:
            try:
                resp = await client.get(self.JOBS_URL)
                resp.raise_for_status()
                soup  = BeautifulSoup(resp.text, "html.parser")

                # Toptal job cards on listing page
                cards = (
                    soup.select(".job-card, .position-card") or
                    soup.select("[class*='JobCard']")        or
                    soup.select("article.job")               or
                    soup.select(".opening")
                )

                if not cards:
                    print("[Toptal] No cards found — trying alternative selectors")
                    # Fallback: grab all links that look like job postings
                    cards = soup.select("a[href*='/talent/apply/']")

                for card in cards[:15]:
                    try:
                        if card.name == "a":
                            # anchor fallback
                            title   = card.get_text(strip=True)
                            href    = card.get("href", "")
                            company = "Toptal Client"
                            desc    = title
                        else:
                            title_el = (
                                card.select_one("h2 a, h3 a, .title a") or
                                card.select_one("h2, h3, .title")
                            )
                            if not title_el:
                                continue
                            title   = title_el.get_text(strip=True)
                            href    = title_el.get("href") or card.select_one("a", href=True)
                            if hasattr(href, "get"):
                                href = href.get("href", "")
                            company_el = card.select_one(".company, .client")
                            company    = (
                                company_el.get_text(strip=True)
                                if company_el else "Toptal Client"
                            )
                            desc_el    = card.select_one("p, .description")
                            desc       = (
                                desc_el.get_text(strip=True)
                                if desc_el else title
                            )

                        if not href:
                            continue
                        if not href.startswith("http"):
                            href = f"https://www.toptal.com{href}"

                        searchable = f"{title} {desc}".lower()
                        if not any(term in searchable for term in query_terms):
                            continue

                        results.append(ScrapedJob(
                            title=title,
                            company=company,
                            description=desc[:3000],
                            link=href,
                            apply_url=href,
                            platform=self.platform,
                            location="Remote",
                            easy_apply=False,    # never auto-apply on Toptal
                        ))

                    except Exception:
                        continue

            except Exception as e:
                print(f"[Toptal] Fetch failed: {e}")

        print(f"[Toptal] Total: {len(results)} jobs (notify only)")
        return results
