import asyncio
import hashlib
from app.scrapers.base import ScrapedJob, JobSource

# Remote Scrapers
from app.scrapers.remote.remote_ok      import RemoteOKScraper
from app.scrapers.remote.remotive       import RemotiveScraper
from app.scrapers.remote.we_work_remotely import WeWorkRemotelyScraper
from app.scrapers.remote.nodesk         import NoDeskScraper
from app.scrapers.remote.dynamite_jobs  import DynamiteJobsScraper
# RemoteCo disabled -- Akamai geo-blocks all India IPs at network level

# Indian scrapers
from app.scrapers.indian.naukri         import NaukriScraper
from app.scrapers.indian.linkedin_jobs   import LinkedInJobsScraper
from app.scrapers.indian.linkedin_direct import LinkedInDirectScraper
from app.scrapers.indian.indeed_india   import IndeedIndiaScraper
from app.scrapers.indian.wellfound      import WellfoundScraper
from app.scrapers.indian.cutshort       import CutshortScraper
from app.scrapers.indian.foundit        import FounditScraper
from app.scrapers.indian.shine          import ShineScraper
from app.scrapers.indian.internshala    import IntershalaScraper
from app.scrapers.indian.apna           import ApnaScraper
from app.scrapers.indian.timesjobs      import TimesJobsScraper
from app.scrapers.indian.freshersworld  import FreshersworldScraper
from app.scrapers.indian.hirist         import HiristScraper
from app.scrapers.indian.adzuna         import AdzunaScraper


ALL_SCRAPERS: list[JobSource] = [
    # ── Remote ─────────────────────────────────────────────────────────────
    RemoteOKScraper(),
    RemotiveScraper(),
    WeWorkRemotelyScraper(),
    NoDeskScraper(),
    DynamiteJobsScraper(),

    # ── Indian ─────────────────────────────────────────────────────────────
    NaukriScraper(),
    LinkedInJobsScraper(),
    LinkedInDirectScraper(),   # Playwright-based; runs only when linkedin_scraper creds are set
    IndeedIndiaScraper(),
    WellfoundScraper(),
    CutshortScraper(),
    FounditScraper(),
    ShineScraper(),
    IntershalaScraper(),
    ApnaScraper(),
    TimesJobsScraper(),
    FreshersworldScraper(),
    HiristScraper(),
    AdzunaScraper(),
]


def _dedup_key(job: ScrapedJob) -> str:
    raw = f"{job.company.lower().strip()} | {job.title.lower().strip()}"
    return hashlib.md5(raw.encode()).hexdigest()


async def run_all_scrapers(
    queries: list[str],
    locations: list[str],
) -> list[dict]:
    tasks   = [scraper.scrape(queries, locations) for scraper in ALL_SCRAPERS]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    seen: set[str]           = set()
    all_jobs: list[ScrapedJob] = []

    # ── Per-scraper tracking ──────────────────────────────────────────────────
    report: list[tuple[str, int, str]] = []   # (name, count, status)

    for i, result in enumerate(results):
        scraper_name = ALL_SCRAPERS[i].__class__.__name__.replace("Scraper", "")

        if isinstance(result, Exception):
            safe_msg = str(result).encode("ascii", "replace").decode()
            print(f"[Registry] {scraper_name} FAILED: {safe_msg}")
            report.append((scraper_name, 0, "FAILED"))
            continue

        before = len(all_jobs)
        for job in result:
            key = _dedup_key(job)
            if key not in seen:
                seen.add(key)
                all_jobs.append(job)

        count  = len(all_jobs) - before
        status = "OK" if count > 0 else "NO RESULTS"
        report.append((scraper_name, count, status))

    # ── Scraper Report ────────────────────────────────────────────────────────
    print("\n" + "=" * 58)
    print("  SCRAPER REPORT")
    print("=" * 58)
    print(f"  {'Scraper':<30} {'Jobs':>6}   Status")
    print("-" * 58)
    working = [r for r in report if r[2] == "OK"]
    no_result = [r for r in report if r[2] == "NO RESULTS"]
    failed  = [r for r in report if r[2] == "FAILED"]
    for name, count, status in report:
        icon = "[OK]" if status == "OK" else ("[FAIL]" if status == "FAILED" else "[--]")
        print(f"  {icon} {name:<29} {count:>6}   {status}")
    print("-" * 58)
    print(f"  {'TOTAL UNIQUE':<30} {len(all_jobs):>6}")
    print(f"  Working: {len(working)} | No results: {len(no_result)} | Failed: {len(failed)}")
    print("=" * 58 + "\n")

    return [
        {
            "title":      j.title,
            "company":    j.company,
            "description": j.description,
            "link":       j.link,
            "apply_url":  j.apply_url or j.link,
            "platform":   j.platform,
            "location":   j.location,
            "salary":     j.salary,
            "query":      " | ".join(queries) if queries else "",
            "easy_apply": j.easy_apply,
        }
        for j in all_jobs
    ]
