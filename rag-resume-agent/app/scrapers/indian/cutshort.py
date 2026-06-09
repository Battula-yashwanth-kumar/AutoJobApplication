import os
import re
import json
import asyncio
import time
from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from app.scrapers.base import JobSource, ScrapedJob

_SITEMAP_URL  = "https://cutshort-data.s3.amazonaws.com/cloudfront/public/jobs-sitemap.xml"
_CACHE_PATH   = "data/cutshort_sitemap_cache.txt"
_CACHE_MAX_AGE = 12 * 3600   # refresh every 12 hours
_CONCURRENCY  = 8            # parallel job-page fetches
_MAX_PER_RUN  = 40           # cap total jobs fetched


def _load_cached_urls() -> list[str] | None:
    if not os.path.exists(_CACHE_PATH):
        return None
    age = time.time() - os.path.getmtime(_CACHE_PATH)
    if age > _CACHE_MAX_AGE:
        return None
    with open(_CACHE_PATH, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def _save_cached_urls(urls: list[str]) -> None:
    os.makedirs(os.path.dirname(_CACHE_PATH), exist_ok=True)
    with open(_CACHE_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(urls))


async def _fetch_sitemap(session: AsyncSession) -> list[str]:
    cached = _load_cached_urls()
    if cached:
        print(f"[Cutshort] Loaded {len(cached)} URLs from sitemap cache")
        return cached

    print("[Cutshort] Downloading sitemap (7.7MB)...")
    try:
        resp = await session.get(_SITEMAP_URL, timeout=30)
        resp.raise_for_status()
    except Exception as e:
        print(f"[Cutshort] Sitemap fetch failed: {e}")
        return []

    urls = re.findall(r"<loc>(https://cutshort\.io/job/[^<]+)</loc>", resp.text)
    _save_cached_urls(urls)
    print(f"[Cutshort] Cached {len(urls)} job URLs")
    return urls


def _slug_matches(url: str, query_words: set[str]) -> bool:
    slug = url.split("/job/")[-1].lower()
    return any(w in slug for w in query_words)


async def _fetch_job(session: AsyncSession, url: str) -> ScrapedJob | None:
    try:
        resp = await session.get(url, timeout=15)
        resp.raise_for_status()
    except Exception:
        return None

    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        resp.text, re.DOTALL
    )
    if not match:
        return None

    try:
        data    = json.loads(match.group(1))
        queries = data["props"]["pageProps"]["dehydratedState"]["queries"]
        q0_data = queries[0]["state"]["data"]["data"]

        # Extract from JSON-LD JobPosting
        posting = next(
            (j for j in q0_data.get("seoData", {}).get("jsonlds", [])
             if j.get("@type") == "JobPosting"),
            None,
        )
        if not posting:
            return None

        title   = posting.get("title", "").strip()
        company = posting.get("hiringOrganization", {}).get("name", "Unknown").strip()
        raw_loc = posting.get("jobLocation", {})
        if isinstance(raw_loc, dict):
            addr    = raw_loc.get("address", {})
            location = addr.get("addressLocality", "India") if isinstance(addr, dict) else "India"
        else:
            location = "India"

        # Description: strip HTML
        raw_desc = posting.get("description", "")
        desc_clean = re.sub(r"<[^>]+>", " ", raw_desc).strip()

        # Skills from pageData
        page_data  = q0_data.get("pageData", {})
        skills     = page_data.get("allSkills", [])
        if skills:
            desc_clean += " | Skills: " + ", ".join(skills[:10])

        # Salary
        salary_obj = posting.get("baseSalary", {})
        salary_val = salary_obj.get("value", {}) if isinstance(salary_obj, dict) else {}
        salary = None
        if isinstance(salary_val, dict) and salary_val.get("maxValue"):
            lo = int(salary_val.get("minValue", 0)) // 100000
            hi = int(salary_val.get("maxValue", 0)) // 100000
            salary = f"{lo}-{hi} LPA"

        if not title or not company:
            return None

        return ScrapedJob(
            title=title,
            company=company,
            description=desc_clean[:3000],
            link=url,
            apply_url=url,
            platform="cutshort",
            location=location,
            salary=salary,
        )
    except Exception:
        return None


class CutshortScraper(JobSource):
    """
    Cutshort.io — startup & tech jobs in India.
    Uses the public sitemap (cached 12h) + parallel page fetches.
    Free, no API key needed. Replaces Wellfound.
    """
    platform = "cutshort"

    async def scrape(self, queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        query_words: set[str] = {word for q in queries for word in q.lower().split()}

        results:    list[ScrapedJob] = []
        seen_links: set[str]         = set()

        async with AsyncSession(impersonate="chrome120") as session:
            all_urls = await _fetch_sitemap(session)
            if not all_urls:
                return []

            # Filter sitemap URLs by keyword match on the slug (fast, no HTTP)
            matching = [u for u in all_urls if _slug_matches(u, query_words)]
            print(f"[Cutshort] {len(matching)} URLs match keywords, fetching top {_MAX_PER_RUN}")

            # Sitemap is newest-first; take the freshest ones
            to_fetch = [u for u in matching if u not in seen_links][:_MAX_PER_RUN]

            # Fetch in parallel with concurrency limit
            sem = asyncio.Semaphore(_CONCURRENCY)

            async def fetch_one(url: str) -> ScrapedJob | None:
                async with sem:
                    return await _fetch_job(session, url)

            fetched = await asyncio.gather(*[fetch_one(u) for u in to_fetch])

            for job in fetched:
                if job and job.link not in seen_links:
                    seen_links.add(job.link)
                    results.append(job)

        print(f"[Cutshort] Total: {len(results)} unique jobs")
        return results
