import httpx
import json
import asyncio
from mcp import ClientSession
from mcp.client.sse import sse_client
from app.rag.model import get_llm
from app.config import init_vertex

init_vertex()

MCP_SERVER_URL = "http://localhost:6002/sse"

async def _call_mcp_tool(tool_name: str, arguments: dict) -> dict:
    """Helper to call tools on the Job MCP Server."""
    async with sse_client(MCP_SERVER_URL) as (read, write):
        async with ClientSession(read,write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name,arguments=arguments)
            print(f"[MCP] tool={tool_name} | content count={len(result.content)} | content={result.content}")
            all_items = []
            for item in result.content:
                if item.text:
                    try:
                        parsed = json.loads(item.text)
                        if isinstance(parsed, list):
                            all_items.extend(parsed)
                        else:
                            all_items.append(parsed)
                    except json.JSONDecodeError:
                        pass
            return json.dumps(all_items)   


async def handle_task(task_message: str) -> str:
    llm = get_llm()
    # 1. Determine Intent
    prompt = f"""
    Analyze this user request: '{task_message}'
    Decide between these 3 intents:
    - 'search': User wants to scrape the internet for NEW jobs. (Trigger words: "Find new", "Search linkedin").
    - 'query_sql': User wants to filter the jobs ALREADY SAVED in the database (Trigger words: "Show me", "Get me", "Which saved jobs...").
    - 'list_all': User wants to just see all saved jobs.
    Return ONLY one of the three words exactly.
    """
    intent_resp = llm.invoke(prompt)
    intent = intent_resp.content.strip().lower()
    
    # Intent: Search for new jobs
    if "search" in intent:
        try:
            params = json.loads(task_message.split("Search params: ")[-1])
            return await _call_mcp_tool("search_jobs", params)
        except:
            return await _call_mcp_tool("search_jobs", {"queries": [], "locations": []})
    # Intent: List jobs already in database
    elif "query_sql" in intent:
        sql_prompt =f"""
 Write a PostgreSQL query for this request: '{task_message}'
        The table is called 'jobs'. 
        Columns: link, title, company, description, score, matching_skills, missing_skills, summary, query, status, created_at
        Rules:
        - Return ONLY the raw SQL query, no markdown formatting like ```sql.
        - Use ILIKE for case-insensitive text matching (Example: title ILIKE '%frontend%').
        - NEVER drop or delete tables. ONLY SELECT.
        - ALWAYS order by score DESC.
        """
        sql_query = llm.invoke(sql_prompt).content.strip().replace("```sql", "").replace("```", "").strip()
        print(f"[SQL AGENT] Generated Query: {sql_query}")
        return await _call_mcp_tool("execute_sql_query", {"sql_query": sql_query})

    return await _call_mcp_tool("get_saved_jobs", {})
