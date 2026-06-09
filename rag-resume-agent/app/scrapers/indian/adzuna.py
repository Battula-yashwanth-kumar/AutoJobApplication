"""
Adzuna India — free REST API, aggregates jobs from Naukri, Monster, TimesJobs, LinkedIn & more.

API keys (free, 100 calls/day):
  Register at https://developer.adzuna.com
  Then add via UI → Settings → Account Manager → "Adzuna API" row
    Email field  = App ID
    Password field = App Key

  OR set env vars:
    ADZUNA_APP_ID=...
    ADZUNA_APP_KEY=...
"""

import os
import httpx
from app.scrapers.base import JobSource, ScrapedJob

_BASE = "https://api.adzuna.com/v1/api/jobs/in/search"


def _get_keys() -> tuple[str, str]:
    """Resolve App ID + App Key from DB first, env vars as fallback."""
    try:
        from app.apply.account_store import get_email, get_password
        app_id  = get_email("adzuna")    or os.getenv("ADZUNA_APP_ID",  "")
        app_key = get_password("adzuna") or os.getenv("ADZUNA_APP_KEY", "")
        return app_id.strip(), app_key.strip()
    except Exception:
        return os.getenv("ADZUNA_APP_ID", "").strip(), os.getenv("ADZUNA_APP_KEY", "").strip()


class AdzunaScraper(JobSource):
    """
    Adzuna India — free API (100 calls/day).
    Aggregates jobs from Naukri, Monster, LinkedIn, TimesJobs and more.

    Setup: Settings → Account Manager → Adzuna API
      Email field   → App ID   (from developer.adzuna.com)
      Password field → App Key
    """
    platform = "adzuna"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        app_id, app_key = _get_keys()

        if not app_id or not app_key:
            print("[Adzuna] Skipped — App ID / App Key not configured")
            print("[Adzuna] Register free at https://developer.adzuna.com")
            print("[Adzuna] Then enter keys in: UI → Settings → Account Manager → 'Adzuna API'")
            return []

        results:  list[ScrapedJob] = []
        seen_ids: set[str]          = set()

        async with httpx.AsyncClient(timeout=20) as client:
            for query in queries:
                for location in locations:
                    # Adzuna needs a single city. If the pipeline passes all locations joined
                    # (e.g. "Hyderabad,Bangalore,Remote,India"), search India-wide.
                    if ',' in location:
                        where = ""   # India-wide when multiple locations combined
                    else:
                        where = "" if location.lower() in ("india", "remote", "work-from-home", "anywhere") else location

                    try:
                        resp = await client.get(
                            f"{_BASE}/1",
                            params={
                                "app_id":           app_id,
                                "app_key":          app_key,
                                "what":             query,
                                "where":            where,
                                "results_per_page": 50,
                                "sort_by":          "date",
                                "category":         "it-jobs",
                                "content-type":     "application/json",
                            },
                        )
                        resp.raise_for_status()
                        data = resp.json()
                    except httpx.HTTPStatusError as e:
                        if e.response.status_code == 401:
                            print("[Adzuna] 401 Unauthorised — check App ID / App Key in Account Manager")
                        else:
                            print(f"[Adzuna] HTTP {e.response.status_code} for '{query}'/'{location}'")
                        continue
                    except Exception as e:
                        print(f"[Adzuna] Fetch failed ({query}/{location}): {e}")
                        continue

                    jobs_raw = data.get("results", [])
                    print(
                        f"[Adzuna] '{query}' @ '{location}': {len(jobs_raw)} jobs "
                        f"(total available: {data.get('count', '?')})"
                    )

                    for item in jobs_raw:
                        job_id = str(item.get("id", ""))
                        if not job_id or job_id in seen_ids:
                            continue

                        title       = item.get("title", "").strip()
                        company     = item.get("company", {}).get("display_name", "Unknown").strip()
                        description = item.get("description", "").strip()
                        link        = item.get("redirect_url", "").strip()
                        loc_display = item.get("location", {}).get("display_name", location)
                        salary_min  = item.get("salary_min")
                        salary_max  = item.get("salary_max")

                        salary = None
                        if salary_min and salary_max:
                            lo = int(salary_min) // 100000
                            hi = int(salary_max) // 100000
                            if lo or hi:
                                salary = f"{lo}–{hi} LPA"

                        if not title or not link:
                            continue

                        seen_ids.add(job_id)
                        results.append(ScrapedJob(
                            title=title,
                            company=company,
                            description=description[:3000],
                            link=link,
                            apply_url=link,
                            platform=self.platform,
                            location=loc_display,
                            salary=salary,
                        ))

        print(f"[Adzuna] Total: {len(results)} unique jobs")
        return results
