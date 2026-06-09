# Generates a tailored cover letter from the RAG resume store + job description.

from app.rag.retriever import hybrid_retriever
from app.rag.model import get_llm


def generate_cover_letter(job_title: str, company: str, job_description: str) -> str:
    """Returns a plain-text cover letter ready to paste into ATS forms."""
    resume_context = hybrid_retriever("skills experience projects achievements")
    llm = get_llm()

    prompt = f"""Write a professional cover letter for this job application.

Job Title: {job_title}
Company: {company}
Job Description (excerpt):
{job_description[:1500]}

My Resume / Background:
{resume_context[:1500]}

Instructions:
- 3 short paragraphs, max 300 words total
- Opening: genuine interest in {company} and the {job_title} role (no "I am writing to...")
- Middle: highlight 2-3 specific matching skills from the resume above
- Closing: confident call to action, no begging or filler phrases
- Open with "Hi {company} Team," — never "Dear Hiring Manager"
- Sound like a real person, not a template

Return ONLY the cover letter text. No subject line, no date, no placeholders."""

    resp = llm.invoke(prompt)
    return resp.content.strip()
