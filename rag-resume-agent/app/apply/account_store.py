# Encrypted credential store for all ATS platforms.
#
# Fernet key setup (one-time):
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
#   → paste the output as ATS_FERNET_KEY in your .env
#
# Handlers call get_email() / get_password() which try DB first, then fall back
# to the existing PLATFORM_EMAIL / PLATFORM_PASSWORD env vars — so nothing
# breaks if you haven't populated the DB yet.

import json
import os
import uuid
from typing import Any, Optional

from cryptography.fernet import Fernet, InvalidToken

from app.db import get_connection

# ── Encryption ────────────────────────────────────────────────────────────────

_fernet: Optional[Fernet] = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        key = os.getenv("ATS_FERNET_KEY", "").strip()
        if not key:
            raise RuntimeError(
                "ATS_FERNET_KEY is not set. "
                "Generate one with: python -c \"from cryptography.fernet import Fernet; "
                "print(Fernet.generate_key().decode())\""
            )
        _fernet = Fernet(key.encode())
    return _fernet


def encrypt(plaintext: str) -> str:
    """Encrypt a string. Returns a URL-safe base64 token."""
    return _get_fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    """Decrypt a Fernet token back to plaintext."""
    try:
        return _get_fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as e:
        raise ValueError(
            "Decryption failed — ATS_FERNET_KEY may not match the key used to encrypt"
        ) from e


# ── DB write ──────────────────────────────────────────────────────────────────

def set_credentials(
    platform: str,
    email: str,
    password: str,
    extra_data: dict[str, Any] = None,
) -> None:
    """
    Upsert (insert or update) credentials for a platform.
    Password is encrypted with Fernet before storage.
    extra_data holds any platform-specific fields (e.g. security answers).
    """
    password_enc = encrypt(password)
    extra_json = json.dumps(extra_data or {})

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO ats_accounts (id, platform, email, password_enc, extra_data, updated_at)
            VALUES (%s, %s, %s, %s, %s::jsonb, NOW())
            ON CONFLICT (platform) DO UPDATE
                SET email        = EXCLUDED.email,
                    password_enc = EXCLUDED.password_enc,
                    extra_data   = EXCLUDED.extra_data,
                    updated_at   = NOW()
            """,
            (str(uuid.uuid4()), platform, email, password_enc, extra_json),
        )
        conn.commit()
        print(f"[AccountStore] Saved credentials for '{platform}'")
    finally:
        conn.close()


# ── DB read ───────────────────────────────────────────────────────────────────

def get_credentials(platform: str) -> Optional[dict]:
    """
    Fetch and decrypt stored credentials for a platform.

    Returns dict with keys: email, password, extra_data
    Returns None if no record exists.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT email, password_enc, extra_data FROM ats_accounts WHERE platform = %s",
            (platform,),
        )
        row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        return None

    email, password_enc, extra_data = row
    return {
        "email": email,
        "password": decrypt(password_enc) if password_enc else "",
        "extra_data": extra_data or {},
    }


def get_email(platform: str) -> Optional[str]:
    """
    Get the email/username for a platform.
    Order of resolution: DB → env var PLATFORM_EMAIL
    """
    creds = get_credentials(platform)
    if creds:
        return creds["email"]
    # Env var fallback (keeps backward compat with existing handlers)
    return os.getenv(f"{platform.upper()}_EMAIL")


def get_password(platform: str) -> Optional[str]:
    """
    Get the decrypted password for a platform.
    Order of resolution: DB → env var PLATFORM_PASSWORD
    """
    creds = get_credentials(platform)
    if creds:
        return creds["password"]
    return os.getenv(f"{platform.upper()}_PASSWORD")


def get_extra(platform: str, key: str, default: Any = None) -> Any:
    """Get a single key from extra_data for a platform."""
    creds = get_credentials(platform)
    if creds:
        return creds["extra_data"].get(key, default)
    return default


def list_platforms() -> list[dict]:
    """
    Return all platforms that have stored credentials.
    Passwords are NOT returned — only email + extra_data keys.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT platform, email, extra_data, updated_at
            FROM ats_accounts
            ORDER BY platform
            """
        )
        rows = cur.fetchall()
    finally:
        conn.close()

    return [
        {
            "platform": r[0],
            "email": r[1],
            "extra_data_keys": list((r[2] or {}).keys()),
            "updated_at": r[3].isoformat() if r[3] else None,
        }
        for r in rows
    ]


# ── DB delete ─────────────────────────────────────────────────────────────────

def delete_credentials(platform: str) -> bool:
    """Remove credentials for a platform. Returns True if a row was deleted."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM ats_accounts WHERE platform = %s", (platform,))
        deleted = cur.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


# ── One-shot env-var migration ────────────────────────────────────────────────

_KNOWN_PLATFORMS = [
    "linkedin",
    "naukri",
    "indeed",
    "internshala",
    "wellfound",
    "foundit",
    "shine",
    "timesjobs",
    "hirist",
    "workday",
    "greenhouse",
    "lever",
    "icims",
    "taleo",
    "smartrecruiters",
    "ashby",
]


def populate_from_env() -> dict[str, str]:
    """
    One-shot migration: read PLATFORM_EMAIL + PLATFORM_PASSWORD env vars
    for all known platforms and store them encrypted in the DB.

    Returns a summary dict: { platform: "saved" | "skipped (no creds)" }
    """
    summary: dict[str, str] = {}

    for platform in _KNOWN_PLATFORMS:
        email = os.getenv(f"{platform.upper()}_EMAIL", "").strip()
        password = os.getenv(f"{platform.upper()}_PASSWORD", "").strip()

        if email and password:
            set_credentials(platform, email, password)
            summary[platform] = "saved"
        else:
            summary[platform] = "skipped (no env vars)"

    return summary
