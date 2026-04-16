from mcp.server.fastmcp import FastMCP
from app.config import init_vertex
from app.rag.retriever import hybrid_retriever
from app.rag.job_matcher import match_job

init_vertex()

mcp = FastMCP("Resume Analyst")

@mcp.tool()
def get_resume_context(query:str)->str:
    """ Retrieve relevant resume sections for a given query """
    return hybrid_retriever(query)

@mcp.tool()
def match_job_with_resume(job_description:str)->str:
    """ Score a job description against the stored resume. """
    result = match_job(job_description)
    return result if result else {}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(mcp.sse_app, host="0.0.0.0", port=6003)

