"""Validation and delivery for self-service organization registration."""
from __future__ import annotations

import os
import re
import smtplib
import ssl
from email.message import EmailMessage

from fastapi import HTTPException
from google.auth.transport import requests as google_requests
from google.auth.exceptions import GoogleAuthError
from google.oauth2 import id_token


TENANT_RE = re.compile(r"[a-z][a-z0-9-]{2,62}\Z")
EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+\Z")
MARKETS = {"US", "GB", "IN", "CA", "AU", "DE", "FR", "NL", "SG", "AE"}


def validate_signup(tenant_id: str, name: str, email: str, market: str) -> None:
    if not TENANT_RE.fullmatch(tenant_id):
        raise HTTPException(400, "organization ID must be 3–63 lowercase letters, numbers or hyphens")
    if not name.strip() or len(name.strip()) > 100:
        raise HTTPException(400, "organization name must be 1–100 characters")
    if len(email) > 320 or not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "invalid email")
    if market not in MARKETS:
        raise HTTPException(400, "unsupported market")


def verify_google_credential(credential: str) -> dict:
    client_id = os.getenv("GOOGLE_CLIENT_ID", "")
    if not client_id:
        raise HTTPException(503, "Google sign-in is not configured")
    try:
        claims = id_token.verify_oauth2_token(credential, google_requests.Request(), client_id)
    except (ValueError, GoogleAuthError, ConnectionError):
        raise HTTPException(401, "invalid Google credential") from None
    if not claims.get("email_verified") or not claims.get("sub") or not claims.get("email"):
        raise HTTPException(401, "verified Google email required")
    return claims


def verification_delivery_ready() -> bool:
    return os.getenv("APP_ENV") == "local" or (os.getenv("PUBLIC_BASE_URL", "").startswith("https://") and all(os.getenv(key) for key in ("SMTP_HOST", "SMTP_FROM", "SMTP_USER", "SMTP_PASSWORD")))


def send_verification(email: str, token: str, path: str = "/") -> str | None:
    base = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    url = base + path + "#verify=" + token
    if os.getenv("APP_ENV") == "local":
        return url
    message = EmailMessage()
    message["Subject"] = "Verify your Commerce Intelligence account"
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = email
    message.set_content("Open this link to verify your account. It expires in 24 hours:\n\n" + url)
    if not base.startswith("https://"):
        raise RuntimeError("PUBLIC_BASE_URL must use HTTPS outside local development")
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)
    return None
