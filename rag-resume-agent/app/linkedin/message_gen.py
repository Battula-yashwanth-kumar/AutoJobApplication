from app.rag.model import get_llm


def generate_connection_note(name: str, company: str,
                              job_title: str, resume_summary: str) -> str:
    llm  = get_llm()
    resp = llm.invoke(f"""
Write a LinkedIn connection request note. Strict max 280 characters.
Recipient name: {name}
Company: {company}
Role I am targeting: {job_title}
My background: {resume_summary[:180]}
Rules:
- Address them by name
- Mention {company} specifically
- Sound genuine, not a template
- No emojis, no "hope this finds you well"
- End with a soft question
Return ONLY the note text, nothing else.
""")
    return resp.content.strip()[:279]


def generate_referral_message(name: str, company: str, job_title: str,
                               job_link: str, resume_summary: str,
                               is_new_connection: bool) -> str:   # fixed: was is_new_boolean
    llm    = get_llm()
    opener = (
        "Thanks for accepting my connection request!"
        if is_new_connection                          # fixed: was referencing undefined variable
        else "Hope you're doing well!"
    )
    resp = llm.invoke(f"""
Write a LinkedIn referral request message. Strict max 450 characters.
Opener: {opener}
Recipient first name: {name.split()[0]}
Company: {company}
Role: {job_title}
Job link: {job_link}
My background: {resume_summary[:180]}
Rules:
- Warm and personal, reference {company} specifically
- Mention 1-2 relevant skills for {job_title}
- Include the job link naturally in the message
- Ask clearly but politely if they can refer or recommend you
- Confident tone, not desperate
Return ONLY the message text.
""")
    return resp.content.strip()[:449]


def generate_followup_message(name: str, company: str,
                               job_title: str, job_link: str) -> str:
    llm  = get_llm()
    resp = llm.invoke(f"""
Write a short LinkedIn follow-up message. Max 250 characters.
Recipient: {name.split()[0]} at {company}
Context: You asked them about a referral for {job_title} ({job_link}) a week ago.
No response yet. Follow up politely without being pushy.
Return ONLY the message text.
""")
    return resp.content.strip()[:249]
