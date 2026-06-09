import json
from curl_cffi.requests import AsyncSession
from app.scrapers.base import JobSource, ScrapedJob

# Algolia credentials extracted from DynamiteJobs client-side JS (public search-only key)
_ALGOLIA_APP = "49HKL9G3SB"
_ALGOLIA_KEY = "578864e6f2d8bc38a05a8f3302d5a9ac"
_ALGOLIA_IDX = "prod_jobs"
_ALGOLIA_URL = f"https://{_ALGOLIA_APP.lower()}-dsn.algolia.net/1/indexes/{_ALGOLIA_IDX}/query"

# Tech-relevant category slugs on DynamiteJobs
_TECH_CATEGORIES = {
    "development", "engineering", "devops", "data", "data-science",
    "product", "design", "technical-support", "cybersecurity", "qa",
    "machine-learning", "ai", "cloud", "mobile", "backend", "frontend",
}


class DynamiteJobsScraper(JobSource):
    """DynamiteJobs — remote-only job board, powered by Algolia search."""
    platform = "dynamitejobs"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_slugs: set[str]         = set()

        async with AsyncSession(impersonate="chrome120") as session:
            for query in queries:
                payload = json.dumps({
                    "query":                      query,
                    "hitsPerPage":                40,
                    "page":                       0,
                    "facetFilters":               ["flags.isVisible:true", "flags.isBlocked:false"],
                    "removeWordsIfNoResults":     "lastWords",
                    "disableExactOnAttributes":   ["description"],
                })

                print(f"[DynamiteJobs] Querying Algolia for: '{query}'")
                try:
                    resp = await session.post(
                        _ALGOLIA_URL,
                        data=payload,
                        timeout=20,
                        headers={
                            "X-Algolia-API-Key":        _ALGOLIA_KEY,
                            "X-Algolia-Application-Id": _ALGOLIA_APP,
                            "Content-Type":             "application/json",
                            "Referer":                  "https://dynamitejobs.com/",
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                except Exception as e:
                    print(f"[DynamiteJobs] Request failed: {e}")
                    continue

                hits = data.get("hits", [])
                if not hits:
                    print(f"[DynamiteJobs] No hits for '{query}'")
                    continue

                for hit in hits:
                    try:
                        title = (hit.get("title") or "").strip()
                        if not title:
                            continue

                        slug = hit.get("slug") or hit.get("objectID") or ""
                        if not slug or slug in seen_slugs:
                            continue

                        # Filter to tech-relevant categories only
                        primary = hit.get("primaryCategory") or {}
                        cat_slug = primary.get("slug", "") if isinstance(primary, dict) else ""
                        all_cats = hit.get("categories") or []
                        cat_slugs = {c.get("slug", "") for c in all_cats if isinstance(c, dict)}
                        cat_slugs.add(cat_slug)
                        if not cat_slugs.intersection(_TECH_CATEGORIES):
                            continue

                        company_obj = hit.get("company") or {}
                        company = (
                            company_obj.get("name")
                            if isinstance(company_obj, dict)
                            else str(company_obj)
                        ) or "Unknown"

                        link = f"https://dynamitejobs.com/job/{slug}"

                        skills_str = " ".join(
                            s.get("name", "") for s in (hit.get("skills") or [])
                        )
                        description = (hit.get("description") or f"{title} at {company}").strip()
                        if skills_str:
                            description += f" | Skills: {skills_str}"

                        seen_slugs.add(slug)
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

        print(f"[DynamiteJobs] Total: {len(results)} unique jobs")
        return results
