import json
import asyncio
from mcp import ClientSession
from mcp.client.sse import sse_client
from app.rag.model import get_llm
from app.config import init_vertex

init_vertex()

MCP_SERVER_URL = "http://localhost:6004/sse"

async def _call_mcp_tool(tool_name: str, arguments: dict):
    async with sse_client(MCP_SERVER_URL) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            return result.content[0].text

async def handle_task(task_message: str) -> str:
    """
    Handles outreach tasks: searching for recruiters and sending requests.
    """
    llm = get_llm()
    
    # Extract intent and parameters
    prompt = f"""
Analyze this outreach request: {task_message}
Capabilities: find_recruiters (needs 'company'), send_request (needs 'profile_url', 'message').
Return JSON with 'action' and 'params'.
"""
    # Simple extraction logic for demo
    msg = task_message.lower()
    
    if "find" in msg or "company" in msg:
        # Extract company name - very simple logic
        company = task_message.split("at")[-1].strip() if "at" in task_message else "Target Company"
        result = await _call_mcp_tool("find_recruiters", {"company_name": company})
        return result

    elif "send" in msg or "connect" in msg:
        # Logic for sending a request
        return "Connection request queued."

    return "Outreach agent: I can find recruiters or send connection requests. How can I help?"
