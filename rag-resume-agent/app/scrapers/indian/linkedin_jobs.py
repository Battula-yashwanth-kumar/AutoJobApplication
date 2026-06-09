import os
import asyncio
from apify_client import ApifyClient
from app.scrapers.base import JobSource, ScrapedJob


class LinkedInJobsScraper(JobSource):
    """
    Wraps the existing Apify LinkedIn job scraper (actor JkfTWxtpgfvcRQn3p).
    Uses Apify's infrastructure — no direct LinkedIn login needed,
    no risk of account blocking.
    """
    platform   = "linkedin"
    ACTOR_ID   = "JkfTWxtpgfvcRQn3p"

    def _fetch_for_query(self, query: str, location: str) -> list[ScrapedJob]:
        """Synchronous Apify call — wrapped in asyncio.to_thread by scrape()."""
        token = os.getenv("APIFY_API_TOKEN", "")
        if not token:
            print("[LinkedIn] APIFY_API_TOKEN not set — skipping")
            return []

        client    = ApifyClient(token)
        max_jobs  = int(os.getenv("MAX_JOBS", 11))

        run_input = {
            "job_title":        query.strip(),
            "location":         location,
            "jobs_entries":     max_jobs,
            "company_names":    [],
            "experience_level": "2",    # Mid-Senior
            "job_type":         "F",    # Full-time
            "work_schedule":    "1",    # Any
            "job_post_time":    "",
            "start_jobs":       0,
        }

        try:
            print(f"[LinkedIn/Apify] Fetching: '{query}' in '{location}'")
            run     = client.actor(self.ACTOR_ID).call(run_input=run_input)
            dataset = client.dataset(run["defaultDatasetId"])
        except Exception as e:
            print(f"[LinkedIn/Apify] Actor call failed: {e}")
            return []

        results: list[ScrapedJob] = []

        for item in dataset.iterate_items():
            title       = item.get("title")       or item.get("job_title",    "")
            company     = item.get("company")      or item.get("company_name", "")
            description = item.get("description")  or item.get("job_description", "") or ""
            link        = (
                item.get("url") or
                item.get("job_link") or
                item.get("job_url") or
                ""
            )
            location_str = item.get("location") or location

            # Easy Apply flag if actor returns it
            easy_apply = bool(item.get("easyApply") or item.get("easy_apply", False))

            if not title or not link:
                continue

            results.append(ScrapedJob(
                title=title,
                company=company or "Unknown",
                description=description[:3000],
                link=link,
                apply_url=link,
                platform=self.platform,
                location=location_str,
                easy_apply=easy_apply,
            ))

        print(f"[LinkedIn/Apify] '{query}' in '{location}': {len(results)} jobs")
        return results

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        """
        Runs Apify calls concurrently across all query+location combinations
        using asyncio.to_thread (Apify client is synchronous).
        """
        seen_links: set[str]        = set()
        all_results: list[ScrapedJob] = []

        tasks = [
            asyncio.to_thread(self._fetch_for_query, query, location)
            for query    in queries
            for location in locations
        ]
        batches = await asyncio.gather(*tasks, return_exceptions=True)

        for batch in batches:
            if isinstance(batch, Exception):
                print(f"[LinkedIn/Apify] Batch error: {batch}")
                continue
            for job in batch:
                if job.link not in seen_links:
                    seen_links.add(job.link)
                    all_results.append(job)

        print(f"[LinkedIn/Apify] Total unique: {len(all_results)} jobs")
        return all_results
