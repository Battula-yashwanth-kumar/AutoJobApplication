import httpx
from app.scrapers.base import JobSource,ScrapedJob

class RemotiveScraper(JobSource):
    platform = "remotive"
    API_URL = "https://remotive.com/api/remote-jobs"
    
    # Map from your job query keywords → Remotive category slugs
    CATEGORY_MAP = {
        "software":         "software-dev",
        "backend":          "software-dev",
        "frontend":         "software-dev",
        "full stack":       "software-dev",
        "fullstack":        "software-dev",
        "data":             "data",
        "devops":           "devops-sysadmin",
        "machine learning": "data",
        "ai":               "software-dev",
        "genai":            "software-dev",
    }
    
    async def scrape(self,queries: list[str], locations: list[str]) -> list[ScrapedJob]:
        # Determin which Remotive categories to pull
        categories: set[str] = set()
        for q in queries:
            q_lower = q.lower()
            for keyword,cat in self.CATEGORY_MAP.items():
                if keyword in q_lower:
                    categories.add(cat)
        if not categories:
            categories = {"software-dev"}
        
        results:list[ScrapedJob] = []
        query_words = {word for q in queries for word in q.lower().split()}
        
        async with httpx.AsyncClient(timeout=15) as client:
            for category in categories:
                try:
                    resp = await client.get(
                        self.API_URL,
                        params={"category": category, "limit": 50},
                    )
                    resp.raise_for_status()
                    jobs_raw = resp.json().get("jobs",[])
                except Exception as e:
                    print(f"[Remotive] Fetch failed for category '{category}': {e}")
                    continue
                for item in jobs_raw:
                    title = item.get("title","")
                    company = item.get("company_name","")
                    description = item.get("description","")
                    link = item.get("url","")
                    candidate_location = item.get("candidate_required_location","Worldwide")
                    apply_url = link
                    salary = item.get("salary","")
                    searchable = f"{title} {description}".lower()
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
                        location=candidate_location,
                        salary=salary
                    ))
        print(f"[Remotive] Found {len(results)} relevant jobs across categories: {categories}")
        return results  
                    