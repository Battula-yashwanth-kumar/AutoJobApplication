import os.path
import time
import json
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from app.rag.model import get_llm
from app.services.job_service import update_job_status, save_job, job_exists
from app.services.job_fetcher import fetch_jobs
from app.rag.job_matcher import match_job

# Changed from '.readonly' to '.modify' so we can mark emails as read
SCOPES = ['https://www.googleapis.com/auth/gmail.modify']

def get_gmail_service():
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json',SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json',SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.json','w') as token:
            token.write(creds.to_json())
    return build('gmail','v1',credentials=creds)

def sync_job_status():
    try:
        service=get_gmail_service()
    except Exception as e:
        print(f"[EmailSync] Skipped — Gmail auth failed: {e}")
        print("[EmailSync] Re-auth needed: delete token.json and run 'Sync Emails' from the dashboard")
        return
    # Adding maxResults=3 to prevent Vertex AI 429 Rate Limiting crashes
    results = service.users().messages().list(userId='me',q='is:unread', maxResults=3).execute()
    message = results.get('messages',[])
    llm = get_llm()
    for msg in message:
        time.sleep(15)
        txt = service.users().messages().get(userId='me',id=msg['id']).execute()
        snippet = txt.get('snippet',"")
        prompt = f"""
        Analyze this email snippet:
        '{snippet}'
        
        Determine if it is:
        1. A job application confirmation ('applied')
        2. A job rejection ('rejected')
        3. An interview invitation ('interview')
        4. A LinkedIn Job Opening Alert ('job_alert')
        
        If it's an application, rejection, or interview, extract the Company and Title.
        If it's a LinkedIn job alert, extract the job role (query) and location.
        
        Return ONLY valid JSON:
        {{
            "category": "applied" | "rejected" | "interview" | "job_alert" | "none",
            "company": "Company Name or null",
            "title": "Job Title or null",
            "query": "Extracted job role or null",
            "location": "Extracted location or null"
        }}
        """
        try:
            res = llm.invoke(prompt).content.strip().replace("```json"," ").replace("```"," ")
            data = json.loads(res)
            category = data.get("category", None)
        except Exception as e:
            print(f"[Email Error] LLM Parsing or Quota Error for email {msg['id']}: {e}")
            time.sleep(10) # Wait a bit before trying the next email
            continue
        
        try:
            if category in ['applied','rejected','interview']:
                company = data.get("company")
                title = data.get("title")
                if company and title:
                    updated = update_job_status(company,title,category)
                    if updated:
                        print(f"[Email] Updated {company} - {title} -> {category}")
            elif category == "job_alert":
                query = data.get("query")
                location = data.get("location")
                if not location or str(location).lower() in ["null", "none"]:
                    location = "Remote" # Default fallback
                if query:
                    print(f"[Email] Found Job Alert for '{query}' in '{location}'. Fetching & Matching...")
                    
                    # 1. Fetch new jobs from Apify based on the email alert
                    new_jobs = fetch_jobs(queries=[query], locations=[location])
                    
                    # 2. Match them against your resume & score them
                    for job in new_jobs:
                        if not job_exists(job.get("link", "")):
                            match_res = match_job(job.get("description", ""))
                            # 3. Save to database if Match Score is >= 80%
                            if match_res and match_res.get("score", 0) >= 80:
                                full_job = {**job, **match_res, "status": "not applied"}
                                save_job(full_job)
                                print(f"[Email] Automatically saved highly matched job: {job['title']} at {job['company']}")
            # Mark email as read so we don't process it again
            service.users().messages().batchModify(
                userId='me', 
                body={'ids': [msg['id']], 'removeLabelIds': ['UNREAD']}
            ).execute()
            
        except Exception as e:
            print(f"[Email Error] Failed to process email {msg['id']}: {e}")
            
        # Hard sleep for 15 seconds between emails to respect Google's exact quotas
        print("Sleeping 15 seconds to respect Vertex AI Quotas...")
        time.sleep(15)
