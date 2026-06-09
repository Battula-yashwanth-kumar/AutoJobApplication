import json
from curl_cffi.requests import AsyncSession
from app.scrapers.base import JobSource, ScrapedJob

# TimesJobs internal search API (discovered via Playwright network interception)
_API_URL = "https://tjapi.timesjobs.com/search/api/v1/search/jobs/list"


class TimesJobsScraper(JobSource):
    """TimesJobs — Indian job portal, uses internal REST API directly."""
    platform = "timesjobs"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        results:    list[ScrapedJob] = []
        seen_ids:   set[str]         = set()

        async with AsyncSession(impersonate="chrome120") as session:
            for query in queries:
                for location in locations:
                    loc = "" if location.lower() in ("india", "remote") else location
                    payload = json.dumps({
                        "keyword":        query.strip(),
                        "location":       loc,
                        "experience":     "",
                        "page":           "1",
                        "size":           "20",
                        "jobFunctions":   [],
                        "company":        "",
                        "industry":       "",
                        "functionAreaId": "",
                        "jobFunction":    "",
                    })

                    print(f"[TimesJobs] Scraping: '{query}' in '{location}'")
                    try:
                        resp = await session.post(
                            _API_URL,
                            data=payload,
                            timeout=20,
                            headers={
                                "Content-Type": "application/json",
                                "Referer":      "https://www.timesjobs.com/",
                                "Origin":       "https://www.timesjobs.com",
                            },
                        )
                        resp.raise_for_status()
                        data = resp.json()
                    except Exception as e:
                        print(f"[TimesJobs] Request failed: {e}")
                        continue

                    jobs = data.get("jobs", [])
                    if not jobs:
                        print(f"[TimesJobs] No jobs for '{query}' in '{location}'")
                        continue

                    for job in jobs:
                        try:
                            title      = (job.get("title") or "").strip()
                            company    = (job.get("company") or "Unknown").strip()
                            job_id     = str(job.get("jobId") or "")
                            detail_url = (job.get("jobDetailUrl") or "").strip()

                            if not title or not detail_url:
                                continue
                            if job_id and job_id in seen_ids:
                                continue

                            job_location = (job.get("location") or location).strip()
                            skills       = (job.get("skills") or "").strip()
                            description  = (job.get("description") or f"{title} at {company}").strip()
                            if skills:
                                description += f" | Skills: {skills}"

                            exp_from = job.get("experienceFrom")
                            exp_to   = job.get("experienceTo")
                            if exp_from is not None and exp_to is not None:
                                description += f" | Experience: {exp_from}-{exp_to} yrs"

                            low_sal  = job.get("lowSalary",  0)
                            high_sal = job.get("highSalary", 0)
                            currency = job.get("currency", "INR")
                            salary   = None
                            if high_sal:
                                salary = f"{low_sal}-{high_sal} {currency}"

                            if job_id:
                                seen_ids.add(job_id)
                            results.append(ScrapedJob(
                                title=title,
                                company=company,
                                description=description[:3000],
                                link=detail_url,
                                apply_url=detail_url,
                                platform=self.platform,
                                location=job_location,
                                salary=salary,
                            ))

                        except Exception:
                            continue

        print(f"[TimesJobs] Total: {len(results)} unique jobs")
        return results
