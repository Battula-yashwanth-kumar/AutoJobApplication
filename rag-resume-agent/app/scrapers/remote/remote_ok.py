import httpx
from app.scrapers.base import JobSource, ScrapedJob

class RemoteOKScraper(JobSource):
    platform = "remoteok"
    API_URL = "https://remoteok.com/api"
    
    async def scrape(self,queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        headers ={"user-Agent": "Mozilla/5.0 (compatible; JobAgent/1.0)"}
        try:
            async with httpx.AsyncClient(headers=headers,timeout=15) as client:
                resp = await client.get(self.API_URL)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            print(f"[RemoteOk] Fetch failed: {e}")
            return []
        
        # first element is metadata, skip it
        jobs_raw = [item for item in data if isinstance(item,dict) and "position" in item]
        
        results: list[ScrapedJob]=[]
        # Split each query into individual words so "backend engineer" matches
        # jobs that say "backend" and "engineer" separately.
        query_words = {word for q in queries for word in q.lower().split()}

        for item in jobs_raw:
            title = item.get("position","")
            company = item.get("company","")
            description = item.get("description","")
            tags = " ".join(item.get("tags",[]))
            link = item.get("url","")
            apply_url = item.get("apply_url") or link
            location = item.get("location","Remote")

            searchable = f"{title} {description} {tags}".lower()
            if not any(word in searchable for word in query_words):
                continue
            if not title or not company or not link:
                continue
            
            results.append(ScrapedJob(
                title=title,
                company=company,
                description=description[:3000],
                link=link,
                platform=self.platform,
                apply_url=apply_url,
                location=location   
            ))
            
        print(f"[RemoteOk] Found {len(results)} relevant jobs")
        return results
    