import uuid
import asyncio
from mcp.server.fastmcp import FastMCP
from app.services.job_fetcher import fetch_jobs
from app.services.job_service import save_job, job_exists
from app.db import get_connection

mcp = FastMCP("Job Finder")

@mcp.tool()
async def search_jobs(queries:list=None,locations:list=None,max_jobs:int=1)->list:
    """ Fetch jobs for multiple titles across multiple locations from LinkedIn via Apify for the given query. """
    return await asyncio.to_thread(fetch_jobs, queries=queries, locations=locations)


@mcp.tool()
def check_jobs_exists(link: str)->bool:
    """ Check if job already exists in database. """
    return job_exists(link)

@mcp.tool()
def execute_sql_query(sql_query:str)->list:
    """ Execute a SELECT SQL query against the jobs database and return the results. """
    try:
        conn=get_connection()
        cursor=conn.cursor()
        if not sql_query.strip().upper().startswith("SELECT"):
            return [{"error": "Only SELECT queries are allowrd for safety."}]
        cursor.execute(sql_query)
        cols = [col[0] for col in cursor.description]
        return [dict(zip(cols,row)) for row in cursor.fetchall()]
    except Exception as e:
        from app.db import conn
        conn.rollback()
        return [{"error": str(e)}]

@mcp.tool()
def store_job(title:str, company:str, description:str,link:str,score:int, matching_skills:list, missing_skills:list, summary: str, query:str):
    """ Save a matched job to database. """
    return save_job({
        "title":title,
        "company":company,
        "description":description,
        "link":link,
        "score":score,
        "matching_skills":matching_skills,
        "missing_skills":missing_skills,
        "summary":summary,
        "query":query
    })

@mcp.tool()
def get_saved_jobs()->list:
    """ Fetch all matched jobs stored in the database. """
    from app.services.job_service import get_all_jobs
    return get_all_jobs()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(mcp.sse_app, host="0.0.0.0", port=6002)