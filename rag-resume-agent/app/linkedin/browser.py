import asyncio, os, random
from playwright.async_api import BrowserContext, Page

PROFILE_DIR = "data/linkedin_profile"


def _get_linkedin_credentials() -> tuple[str, str]:
    """
    Reads LinkedIn credentials. Priority:
      1. ats_accounts DB (set via dashboard → Accounts)
      2. LINKEDIN_EMAIL / LINKEDIN_PASSWORD env vars (.env)
    Called at login time, not at import — so DB changes take effect immediately.
    """
    try:
        from app.apply.account_store import get_email, get_password
        email    = get_email("linkedin")    or os.getenv("LINKEDIN_EMAIL", "")
        password = get_password("linkedin") or os.getenv("LINKEDIN_PASSWORD", "")
        return email, password
    except Exception:
        return os.getenv("LINKEDIN_EMAIL", ""), os.getenv("LINKEDIN_PASSWORD", "")


async def random_delay(min_s: float = 1.5, max_s: float = 4.0):
    await asyncio.sleep(random.uniform(min_s, max_s))


async def human_type(page: Page, selector: str, text: str):
    # Wait for element to be visible before trying to focus it
    await page.wait_for_selector(selector, state="visible", timeout=15000)
    await page.click(selector)          # click first — more reliable than focus alone
    await asyncio.sleep(0.3)
    for char in text:
        await page.keyboard.type(char, delay=random.randint(60, 140))
        if random.random() < 0.04:
            await asyncio.sleep(random.uniform(0.2, 0.6))


async def get_browser_context(playwright) -> BrowserContext:
    os.makedirs(PROFILE_DIR, exist_ok=True)
    return await playwright.chromium.launch_persistent_context(
        user_data_dir=PROFILE_DIR,
        headless=False,
        args=["--start-maximized"],
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        )
    )


async def ensure_logged_in(context: BrowserContext) -> Page:
    page = await context.new_page()
    await page.goto("https://www.linkedin.com/feed/")
    await random_delay(2, 4)

    if "login" in page.url or "authwall" in page.url:
        email, password = _get_linkedin_credentials()
        if not email or not password:
            print("[LinkedIn] ERROR: No credentials found. Set them via dashboard → Accounts or LINKEDIN_EMAIL/.env")
            return page

        print(f"[LinkedIn] Session expired — logging in as {email}...")
        await page.goto("https://www.linkedin.com/login", wait_until="load")
        await random_delay(1, 2)

        # LinkedIn renders TWO sets of inputs — hidden (:r0:/:r1:) + visible (:r3:/:r4:).
        # The visible email field has autocomplete="username webauthn" (unique).
        # The visible password field is the second input[type="password"] in the DOM.
        # We target only the visible ones using Playwright's :visible filter.
        email_loc    = page.locator('input[type="email"]:visible').first
        password_loc = page.locator('input[type="password"]:visible').first

        try:
            await email_loc.wait_for(state="visible", timeout=15000)
            print("[LinkedIn] Found visible email field")
        except Exception:
            print(f"[LinkedIn] Email field not visible after 15s (url={page.url})")
            print("[LinkedIn] Complete login manually in the browser — worker will wait up to 3 min.")
            for _ in range(36):
                await asyncio.sleep(5)
                if "login" not in page.url and "authwall" not in page.url:
                    print("[LinkedIn] Manual login detected — continuing.")
                    return page
            print("[LinkedIn] Timeout waiting for manual login.")
            return page

        await email_loc.click()
        await asyncio.sleep(0.4)
        await email_loc.fill(email)
        await random_delay(0.5, 1.5)

        await password_loc.click()
        await asyncio.sleep(0.4)
        await password_loc.fill(password)
        await random_delay(0.5, 1.0)

        # LinkedIn's Sign In button has type="button" (not "submit") and appears twice
        # (one hidden duplicate, one visible). Use .last to get the visible one.
        sign_in_btn = page.locator('button', has_text="Sign in").last
        await sign_in_btn.wait_for(state="visible", timeout=8000)
        await sign_in_btn.click()
        await random_delay(2, 3)

        # Poll for mobile 2FA approval — LinkedIn pushes a notification to the
        # mobile app; user has up to 3 minutes to approve from their phone.
        print("[LinkedIn] Waiting for mobile 2FA approval (up to 3 min)...")
        approved = False
        for attempt in range(36):        # 36 × 5 s = 3 minutes
            await asyncio.sleep(5)
            current_url = page.url
            blocked_keywords = ("login", "authwall", "checkpoint", "challenge", "verify")
            if not any(k in current_url for k in blocked_keywords):
                print(f"[LinkedIn] 2FA approved after ~{(attempt + 1) * 5}s.")
                approved = True
                break
            print(f"[LinkedIn] Waiting for 2FA... {(attempt + 1) * 5}s / 180s")

        if not approved:
            print("[LinkedIn] 3-minute timeout — 2FA may not have been approved.")
        else:
            print("[LinkedIn] Logged in.")
    else:
        print("[LinkedIn] Session active.")

    return page
