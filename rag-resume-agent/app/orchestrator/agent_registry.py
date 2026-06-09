import httpx,os
from typing import Dict, List

class AgentRegistry:
    def __init__(self,seeds:List[str]):
        self.seeds = seeds
        self.agents: Dict[str,dict]={}
        
    def discover(self):
        for url in self.seeds:
            url = url.strip()
            if not url : continue
            try:
                resp = httpx.get(f"{url}/.well-known/agent.json",timeout=5.0)
                if resp.status_code == 200:
                    card = resp.json()
                    self.agents[card['id']] = {**card, "url": card.get("url",url)}
                    print(f"[Registry] Registered: {card['name']}")
                    
            except Exception as e :
                print(f"[Registry] Agent at {url} offline: {e}")
                
    def get_descriptions(self)-> str:
        return "\n".join([f"- {aid}: {c['description']}" for aid,c in self.agents.items()])
    
SEED_URLS = os.getenv("AGENT_SEEDS", "http://localhost:5002,http://localhost:5003,http://localhost:5004").split(",")
REGISTRY =AgentRegistry(SEED_URLS)
REGISTRY.discover()
                    
        