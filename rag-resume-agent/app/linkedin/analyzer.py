import json
from app.rag.model import get_llm


def analyze_conversation(messages: list[dict],
                          job_link: str,
                          job_title: str) -> dict:   # fixed: return type was ->str
    """
    Returns:
      recommended_action: 'send_referral' | 'follow_up' | 'skip'
      already_asked: bool
      already_referred: bool
      reason: str
    """
    if not messages:
        return {
            "recommended_action": "send_referral",
            "already_asked":      False,
            "already_referred":   False,
            "reason":             "No conversation history found"
        }

    convo = "\n".join([
        f"{m['sender']} [{m['timestamp']}]: {m['text']}"
        for m in messages[-20:]
    ])

    llm  = get_llm()
    # fixed: f-string dict literal braces escaped as {{ }} to avoid SyntaxError
    resp = llm.invoke(f"""
Analyze this LinkedIn conversation and decide the next action.

Job being targeted:
- Title: {job_title}
- Link:  {job_link}

Conversation (latest 20 messages):
{convo}

Return ONLY valid JSON:
{{
  "already_asked":       true or false,
  "already_referred":    true or false,
  "last_asked_days_ago": null or integer,
  "recommended_action":  "send_referral" or "follow_up" or "skip",
  "reason":              "one sentence"
}}

Decision rules:
- job link found in messages AND referral requested -> already_asked: true
- they responded positively (yes, sure, happy to)  -> already_referred: true -> skip
- already_asked + no reply in 7+ days              -> follow_up
- already_asked + no reply < 7 days               -> skip
- no referral ever requested                       -> send_referral
""")

    try:
        return json.loads(
            resp.content.strip().replace("```json", "").replace("```", "")
        )
    except Exception:
        return {
            "recommended_action": "send_referral",
            "already_asked":      False,
            "already_referred":   False,
            "reason":             "Could not parse conversation"
        }
