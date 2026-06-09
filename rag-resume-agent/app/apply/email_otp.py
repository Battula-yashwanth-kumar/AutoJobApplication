# Reads OTP codes and verification links from Gmail during ATS form fills.
# Reuses get_gmail_service() from email_service — no extra OAuth setup needed.

import re
import time
import base64
import asyncio
from typing import Optional
from playwright.async_api import Page

from app.services.email_service import get_gmail_service

# ── Regex patterns ────────────────────────────────────────────────────────────

_OTP_RE = re.compile(
    r"""
    (?:
        (?:otp|code|pin|passcode|verification\s+code|one[- ]time)
        [\s:=\-]*
    )?
    \b([0-9]{4,8})\b          # 4–8 digit code
    """,
    re.IGNORECASE | re.VERBOSE,
)

_LINK_RE = re.compile(
    r'https?://[^\s"\'<>]{20,}',  # any URL longer than 20 chars
    re.IGNORECASE,
)

# Keywords that help us confirm a link is a verification/magic-link email
_VERIFY_KEYWORDS = re.compile(
    r"verif|confirm|activate|magic.?link|sign.?in|click here",
    re.IGNORECASE,
)

# ── Gmail helpers ─────────────────────────────────────────────────────────────

def _list_recent_messages(service, sender_domain: str, max_results: int = 5) -> list:
    """Return recent unread messages from a given sender domain."""
    q = f"is:unread from:{sender_domain}"
    res = service.users().messages().list(
        userId="me", q=q, maxResults=max_results
    ).execute()
    return res.get("messages", [])


def _get_body_text(service, msg_id: str) -> str:
    """Extract plain-text + html body from a Gmail message."""
    msg = service.users().messages().get(
        userId="me", id=msg_id, format="full"
    ).execute()

    parts_queue = [msg.get("payload", {})]
    texts: list[str] = []

    while parts_queue:
        part = parts_queue.pop()
        mime = part.get("mimeType", "")
        body_data = part.get("body", {}).get("data", "")

        if body_data and mime in ("text/plain", "text/html"):
            decoded = base64.urlsafe_b64decode(body_data + "==").decode(
                "utf-8", errors="ignore"
            )
            texts.append(decoded)

        for sub in part.get("parts", []):
            parts_queue.append(sub)

    # Also include the snippet as a fallback
    texts.append(msg.get("snippet", ""))
    return "\n".join(texts)


def _mark_read(service, msg_id: str) -> None:
    service.users().messages().batchModify(
        userId="me",
        body={"ids": [msg_id], "removeLabelIds": ["UNREAD"]},
    ).execute()


# ── Public API ────────────────────────────────────────────────────────────────

def wait_for_otp(
    sender_domain: str,
    timeout_seconds: int = 120,
    poll_interval: int = 5,
) -> Optional[str]:
    """
    Poll Gmail until an OTP email arrives from sender_domain.

    Args:
        sender_domain: e.g. "workday.com" or "greenhouse.io"
        timeout_seconds: how long to wait before giving up
        poll_interval: seconds between Gmail polls

    Returns:
        The extracted OTP string, or None if timed out.
    """
    service = get_gmail_service()
    deadline = time.time() + timeout_seconds
    seen_ids: set[str] = set()

    print(f"[EmailOTP] Waiting for OTP from *{sender_domain}* (timeout={timeout_seconds}s)")

    while time.time() < deadline:
        messages = _list_recent_messages(service, sender_domain)

        for msg in messages:
            msg_id = msg["id"]
            if msg_id in seen_ids:
                continue
            seen_ids.add(msg_id)

            body = _get_body_text(service, msg_id)
            match = _OTP_RE.search(body)
            if match:
                otp = match.group(1)
                _mark_read(service, msg_id)
                print(f"[EmailOTP] Found OTP: {otp}")
                return otp

        remaining = int(deadline - time.time())
        print(f"[EmailOTP] No OTP yet — {remaining}s remaining, retrying in {poll_interval}s...")
        time.sleep(poll_interval)

    print(f"[EmailOTP] Timed out waiting for OTP from {sender_domain}")
    return None


def wait_for_verification_link(
    sender_domain: str,
    timeout_seconds: int = 120,
    poll_interval: int = 5,
) -> Optional[str]:
    """
    Poll Gmail until a verification/magic-link email arrives from sender_domain.

    Returns:
        The verification URL, or None if timed out.
    """
    service = get_gmail_service()
    deadline = time.time() + timeout_seconds
    seen_ids: set[str] = set()

    print(
        f"[EmailOTP] Waiting for verification link from *{sender_domain}* "
        f"(timeout={timeout_seconds}s)"
    )

    while time.time() < deadline:
        messages = _list_recent_messages(service, sender_domain)

        for msg in messages:
            msg_id = msg["id"]
            if msg_id in seen_ids:
                continue
            seen_ids.add(msg_id)

            body = _get_body_text(service, msg_id)

            # Only consider emails that look like verification emails
            if not _VERIFY_KEYWORDS.search(body):
                seen_ids.discard(msg_id)   # re-check next round
                continue

            links = _LINK_RE.findall(body)
            # Prefer links that contain verify/confirm/activate in the URL itself
            verify_links = [
                l for l in links
                if re.search(r"verif|confirm|activate|token|magic", l, re.IGNORECASE)
            ]
            chosen = verify_links[0] if verify_links else (links[0] if links else None)

            if chosen:
                _mark_read(service, msg_id)
                print(f"[EmailOTP] Found verification link: {chosen[:80]}...")
                return chosen

        remaining = int(deadline - time.time())
        print(
            f"[EmailOTP] No verification link yet — {remaining}s remaining, "
            f"retrying in {poll_interval}s..."
        )
        time.sleep(poll_interval)

    print(f"[EmailOTP] Timed out waiting for verification link from {sender_domain}")
    return None


async def click_verification_link(page: Page, link: str) -> bool:
    """
    Navigate the Playwright page to a verification link and wait for it to settle.

    Returns:
        True if navigation succeeded, False otherwise.
    """
    try:
        print(f"[EmailOTP] Clicking verification link: {link[:80]}...")
        await page.goto(link, timeout=30_000)
        await page.wait_for_load_state("networkidle", timeout=15_000)
        return True
    except Exception as e:
        print(f"[EmailOTP] Failed to navigate to verification link: {e}")
        return False


# ── Async wrappers (for use inside async ATS handlers) ───────────────────────

async def async_wait_for_otp(
    sender_domain: str,
    timeout_seconds: int = 120,
    poll_interval: int = 5,
) -> Optional[str]:
    """Non-blocking version of wait_for_otp for use in async handlers."""
    return await asyncio.to_thread(
        wait_for_otp, sender_domain, timeout_seconds, poll_interval
    )


async def async_wait_for_verification_link(
    sender_domain: str,
    timeout_seconds: int = 120,
    poll_interval: int = 5,
) -> Optional[str]:
    """Non-blocking version of wait_for_verification_link for use in async handlers."""
    return await asyncio.to_thread(
        wait_for_verification_link, sender_domain, timeout_seconds, poll_interval
    )
