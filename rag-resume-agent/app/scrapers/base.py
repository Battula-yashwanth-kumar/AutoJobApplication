from dataclasses import dataclass, field
from typing import Optional

@dataclass
class ScrapedJob:
    title: str
    company: str
    description: str
    link: str
    platform: str
    apply_url: Optional[str]= None
    location: str = "Remote"
    salary: Optional[str]= None
    easy_apply: bool = False # False = notify only, don't auto-apply
    
class JobSource:
    """Base class for all job scrapers. Each platform subclasses this."""
    platform: str = "unknown"
    
    async def scrape(self, queries: list[str],location: list[str]) -> list[ScrapedJob]:
        raise NotImplementedError(f"{self.__class__.__name__} must implement scrape()")