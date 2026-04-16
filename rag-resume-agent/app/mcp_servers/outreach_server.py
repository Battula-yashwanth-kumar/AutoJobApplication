import asyncio
import os
import json
from mcp.server.fastmcp import FastMCP
from apify_client import ApifyClient
from dotenv import load_dotenv

load_dotenv()

mcp = FastMCP("LinkedIn Outreach")

@mcp.tool()
async def find_recruiters(company_name: str) -> list:
    """Find recruiters or HR managers for a specific company on LinkedIn."""
    client = ApifyClient(os.getenv("APIFY_API_TOKEN"))
    
    # Using a generic LinkedIn search actor
    run_input = {
        "queries": [f"Recruiter at {company_name}", f"HR at {company_name}"],
        "max_results": 5
    }
    
    print(f"[Outreach Server] Searching recruiters for: {company_name}")
    try:
        # Note: In production, use the exact Actor ID for LinkedIn Search
        run = client.actor("jS8puvXSaSrkidv7l").call(run_input=run_input)
        dataset = client.dataset(run["defaultDatasetId"])
        return list(dataset.iterate_items())
    except Exception as e:
        return [{"error": str(e)}]

@mcp.tool()
async def send_connection_request(profile_url: str, message: str) -> str:
    """Send a connection request with a personalized message (invitation note)."""
    # This would call a LinkedIn Automation actor
    print(f"[Outreach Server] Sending request to {profile_url} with note: {message[:20]}...")
    return f"Successfully queued connection request for {profile_url}"

if __name__ == "__main__":
    mcp.run()
