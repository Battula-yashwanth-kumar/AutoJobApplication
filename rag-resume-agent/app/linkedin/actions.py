import asyncio, random,uuid
from playwright.async_api import Page
from app.db import get_connection
from app.linkedin.browser import random_delay, human_type
from app.linkedin.safety import (
    can_send_connection,can_send_message,increment_connections,increment_messages,already_asked_referral,already_contacted
)
from app.linkedin.analyzer import analyze_conversation
from app.linkedin.message_gen import (generate_connection_note,generate_referral_message,generate_followup_message)
from app.services.notification_service import create_notification,NotifType

def log_outreach(task_id: str, job_link: str, company: str,profile: dict, action_type: str, status: str, note:str ="", referral_msg: str ="",reason: str =""):
    conn = get_connection()
    try:
        cur  = conn.cursor()
        cur.execute("""
                 INSERT INTO linkedin_outreach_log (id,task_id,job_link, company, profile_url,name,headline,action_type, status, connection_note, referral_msg, reason_skipped) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                 ON CONFLICT DO NOTHING   
                    """,(str(uuid.uuid4()),task_id, job_link,company, profile.get("profile_url",""),profile.get("name",""),profile.get("headline",""), action_type, status,note,referral_msg,reason))
        conn.commit()
        
    finally:
        conn.close()
        
async def search_people_at_company(page:Page, company:str) -> list[dict]:
    """
    Search LinkedIn for employees at a company.
    """
    
    url = (
        f"https://www.linkedin.com/search/results/people/"
        f"?keywords={company}&facetCurrentCompany=true"
    )
    await page.goto(url)
    await random_delay(2,4)

    profiles =[]
    cards = await page.locator('.entity-result__item').all()

    for card in cards[:10]:
        try:
            name_el = card.locator('.entity-result__title-text a')
            name = (await name_el.inner_text()).strip().split("\n")[0]
            href = await name_el.get_attribute("href")
            headline = ""
            hl_el = card.locator('.entity-result__primary-subtitle')
            if await hl_el.is_visible():
                headline = (await hl_el.inner_text()).strip()
            
            if href and name:
                profiles.append({
                    "name": name,
                    "profile_url": href.split("?")[0],
                    "headline": headline
                })
        except Exception:
            continue
    
    return profiles

async def get_first_degree_connections(page: Page, company: str) -> list[dict]:
    """Get 1st-degree connections working at a company."""
    url = (
        f"https://www.linkedin.com/search/results/people/"
        f"?keywords={company}&network=%5B%22F%22%5D"
    )
    await page.goto(url)
    await random_delay(2, 3)

    connections = []
    cards       = await page.locator('.entity-result__item').all()

    for card in cards[:10]:
        try:
            name_el  = card.locator('.entity-result__title-text a')
            name     = (await name_el.inner_text()).strip().split("\n")[0]
            href     = await name_el.get_attribute("href")
            headline = ""
            hl_el    = card.locator('.entity-result__primary-subtitle')
            if await hl_el.is_visible():
                headline = (await hl_el.inner_text()).strip()

            if href and name:
                connections.append({
                    "name":        name,
                    "profile_url": href.split("?")[0],
                    "headline":    headline
                })
        except Exception:
            continue

    return connections  

async def fetch_message_history(page: Page, profile_url: str) -> list[dict]:
    """Open a profile, click Message , scrape conversation."""
    await page.goto(profile_url)
    await random_delay(2,3)
    
    msg_btn = page.locator('button:has-text("Message")').first
    if not await msg_btn.is_visible():
        return []

    await msg_btn.click()
    await random_delay(2,3)

    messages =[]
    items = await page.locator('.msg-s-message-list__event').all()
    for item in items[-20:]:
        try:
            sender = (await item.locator('.msg-s-message-group__name').inner_text()).strip()
            text = (await item.locator('.msg-s-event-listitem__body').inner_text()).strip()
            ts = await item.locator('time').get_attribute('datetime') or ""
            messages.append({"sender":sender,"text":text,"timestamp":ts})
        except Exception:
            continue
        
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    
    return messages


async def send_connection_request(page: Page, profile_url:str, note:str)->dict:
    await page.goto(profile_url)
    await random_delay(2,4)
    
    if await page.locator('button:has-text("Message")').first.is_visible():
        return {"status": "already_connected"}
    if await page.locator('button:has-text("Pending")').first.is_visible():
        return {"status": "already_pending"}
    
    connect_btn = page.locator('button:has-text("Connect")').first
    if not await connect_btn.is_visible():
        more_btn = page.locator('button:has-text("More")').first
        if await more_btn.is_visible():
            await more_btn.click()
            await random_delay(0.5,1.0)
            connect_btn = page.locator('[aria-label*="Connect"]').first
            
    
    if not await connect_btn.is_visible():
         return {"status":"skipped","reason":"Connect button not found"}
        
    await connect_btn.click()
    await random_delay(1,2)
    
    add_note_btn = page.locator('button:has-text("Add a note")').first
    if await add_note_btn.is_visible():
        await add_note_btn.click()
        await random_delay(0.5,1.0)
        await human_type(page,'textarea[name="message"]',note)
        await random_delay(1,2)

    send_btn = page.locator('button:has-text("Send")').first
    if await send_btn.is_visible():
        await send_btn.click()
        return {"status":"sent"}
    
    return {"status":"error","reason": "Send button not found"}

async def send_message_to_profile(page:Page, profile_url:str,message:str)-> dict:
    await page.goto(profile_url)
    await random_delay(2,3)
    
    msg_btn=page.locator('button:has-text("Message")').first
    if not await msg_btn.is_visible():
        return {"status":"skipped","reason":"Not connected"}
    
    await msg_btn.click()
    await random_delay(1,2)
    
    msg_box = page.locator('div[role="textbox"]').last
    await msg_box.click()
    
    for char in message:
        await page.keyboard.type(char,delay=random.randint(50,110))
        if random.random() < 0.03:
            await asyncio.sleep(random.uniform(0.3,0.9))
            
    await random_delay(0.5,1.5)
    await page.keyboard.press("Enter")
    return {"status":"sent"}


async def run_search_and_connect(page:Page, task_id: str,company: str,job_title:str,job_link:str,resume_summary: str):
    """Case 1: Find new people at company and send connection requests."""
    print(f"[Actions] Searching new contacts at {company}...")
    candidates = await search_people_at_company(page,company)
    
    for person in candidates:
        profile_url = person["profile_url"]
        if already_contacted(profile_url):
            print(f"[Actions] Already contacted {person['name']} - skip")
            continue
        
        if not can_send_connection():
            print("[Actions] Daily connection limit reached")
            break

        note  = generate_connection_note(
            person["name"], company,job_title,resume_summary
        )
        result = await send_connection_request(page,profile_url,note)
        
        if result["status"]=="sent":
            increment_connections()
            log_outreach(task_id,job_link,company,person,"connection_request","pending",note=note)
            create_notification(type = NotifType.CONNECTION_SENT,
                                body = f"Sent connection request to {person['name']} at {company}",
                                metadata = {"profile_url": profile_url,"company":company,"job_link":job_link,"name": person["name"]}
            )
            print(f"[Actions] Connection sent -> {person['name']}")
        
        elif result["status"] == "already_connected":
            # They're connected but weren't in 1st-degree search - message directly
            await _send_referral_if_eligible(page,task_id,person,company,job_title,job_link,resume_summary,is_new=False)
            
            await asyncio.sleep(random.uniform(180,360))
            
async def run_message_existing_connections(page:Page,task_id: str,company: str,job_title: str,job_link: str,resume_summary: str):
    """Case 2: Find existing 1st-degree connections and send referral messages."""
    print(f"[Action] Checking existing connections at {company}...")
    connections = await get_first_degree_connections(page,company)
    
    for person in connections:
        await _send_referral_if_eligible(page,task_id,person,company,job_title,job_link,resume_summary,is_new=False)
        await asyncio.sleep(random.uniform(120,200))
        
async def _send_referral_if_eligible(page:Page,task_id: str, person:dict,company: str, job_title: str, job_link: str, resume_summary: str, is_new: bool):
    profile_url = person["profile_url"]
    
    if already_asked_referral(profile_url,job_link):
        print(f"[Actions] Already asked {person['name']} for this job -skip")
        return
    
    if not can_send_message():
        print("[Actions] Daily message limit reached")
        return
    
    history = await fetch_message_history(page,profile_url)
    analysis = analyze_conversation(history,job_link,job_title)
    action  = analysis["recommended_action"]
    
    if action == "skip":
        log_outreach(task_id,job_link,company,person,"skipped","skipped",reason=analysis["reason"])
        print(f"[Actions] Skip {person['name']}: {analysis['reason']}")
        return
    
    if action == "follow_up":
        msg = generate_followup_message(person["name"],company,job_title,job_link)
    else:
        msg = generate_referral_message(person["name"],company,job_title,job_link,resume_summary,is_new_connection=is_new)
        
    result = await send_message_to_profile(page,profile_url,msg)
    
    if result["status"] == "sent":
        increment_messages()
        log_outreach(task_id,job_link,company,person,"message_sent","messaged",referral_msg=msg)
        create_notification(
            type = NotifType.REFERRAL_SENT,
            body = f"Sent referral request to {person['name']} at {company} for {job_title}",
            metadata= {"profile_url": profile_url,"company": company,"job_link": job_link,"job_title": job_title,"name": person["name"]}
            
        )
        print(f"[Actions] Referral message sent -> {person['name']}")
            
        