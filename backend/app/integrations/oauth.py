"""Connecting Google and Microsoft accounts with OAuth 2.0 (authorization code + PKCE)."""

import base64
import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Invalid, NotConfigured, UpstreamError
from app.core.redis import get_redis
from app.core.security import decrypt, encrypt, now
from app.models import OAuthConnection
from app.providers.base import TIMEOUT

STATE_TTL = 600


@dataclass(frozen=True)
class OAuthProvider:
    key: str
    name: str
    authorize_url: str
    token_url: str
    userinfo_url: str
    email_field: str
    scopes: tuple[str, ...]
    extra: dict


def providers() -> dict[str, OAuthProvider]:
    tenant = get_settings().microsoft_tenant
    return {
        "google": OAuthProvider(
            "google", "Google (Gmail and Calendar)", "https://accounts.google.com/o/oauth2/v2/auth",
            "https://oauth2.googleapis.com/token", "https://openidconnect.googleapis.com/v1/userinfo", "email",
            ("openid", "email", "https://www.googleapis.com/auth/gmail.readonly",
             "https://www.googleapis.com/auth/gmail.compose", "https://www.googleapis.com/auth/calendar.events",
             "https://www.googleapis.com/auth/calendar.freebusy"),
            {"access_type": "offline", "prompt": "consent"},
        ),
        "microsoft": OAuthProvider(
            "microsoft", "Microsoft (Outlook and Calendar)",
            f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
            f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token", "https://graph.microsoft.com/v1.0/me", "mail",
            ("openid", "email", "offline_access", "User.Read", "Mail.Read", "Mail.ReadWrite", "Mail.Send", "Calendars.ReadWrite"),
            {"prompt": "select_account"},
        ),
    }  # fmt: skip


def credentials(key: str) -> tuple[str, str]:
    s = get_settings()
    return {"google": (s.google_client_id, s.google_client_secret),
            "microsoft": (s.microsoft_client_id, s.microsoft_client_secret)}[key]  # fmt: skip


def get_provider(key: str) -> OAuthProvider:
    provider = providers().get(key)
    if provider is None:
        raise Invalid("Unknown provider")
    if not all(credentials(key)):
        prefix = key.upper()
        raise NotConfigured(f"{provider.name} is not set up. Set {prefix}_CLIENT_ID and {prefix}_CLIENT_SECRET on the server.",
                            code="oauth_not_configured")  # fmt: skip
    return provider


def redirect_uri(key: str) -> str:
    return f"{get_settings().public_api_url.rstrip('/')}/api/v1/integrations/{key}/callback"


def begin(user_id: uuid.UUID, key: str) -> tuple[str, str]:
    """Returns (URL to send the browser to, browser-binding secret for a cookie)."""
    provider = get_provider(key)
    state, verifier, browser = (
        secrets.token_urlsafe(32),
        secrets.token_urlsafe(64),
        secrets.token_urlsafe(32),
    )
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    record = {"user": str(user_id), "provider": key, "verifier": verifier,
              "browser": hashlib.sha256(browser.encode()).hexdigest()}  # fmt: skip
    get_redis().set(f"oauth:{state}", json.dumps(record), ex=STATE_TTL)
    query = {"client_id": credentials(key)[0], "redirect_uri": redirect_uri(key), "response_type": "code",
             "scope": " ".join(provider.scopes), "state": state, "code_challenge": challenge,
             "code_challenge_method": "S256", **provider.extra}  # fmt: skip
    return f"{provider.authorize_url}?{urlencode(query)}", browser


def finish(
    db: Session, key: str, state: str, code: str, browser: str | None, client: httpx.Client | None = None
) -> OAuthConnection:
    raw = get_redis().getdel(f"oauth:{state}")  # single use
    record = json.loads(raw) if raw else None
    if not record or record["provider"] != key:
        raise Invalid("This sign-in link has expired. Start again from Settings.")
    if not browser or not secrets.compare_digest(
        hashlib.sha256(browser.encode()).hexdigest(), record["browser"]
    ):
        raise Invalid("This sign-in was started in a different browser")
    provider = get_provider(key)
    with client or httpx.Client(timeout=TIMEOUT) as http:
        tokens = _token_request(http, provider, {"grant_type": "authorization_code", "code": code,
                                                 "redirect_uri": redirect_uri(key), "code_verifier": record["verifier"]})  # fmt: skip
        info = http.get(provider.userinfo_url, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        info.raise_for_status()
        profile = info.json()
    user_id = uuid.UUID(record["user"])
    connection = db.scalar(
        select(OAuthConnection).where(OAuthConnection.user_id == user_id, OAuthConnection.provider == key)
    )
    if connection is None:
        connection = OAuthConnection(user_id=user_id, provider=key)
        db.add(connection)
    connection.account_email = profile.get(provider.email_field) or profile.get("userPrincipalName")
    connection.scopes = tokens.get("scope", " ".join(provider.scopes)).split()
    connection.status, connection.last_error = "connected", None
    _store(connection, tokens)
    db.flush()
    return connection


def _token_request(http: httpx.Client, provider: OAuthProvider, data: dict) -> dict:
    client_id, client_secret = credentials(provider.key)
    response = http.post(
        provider.token_url, data={**data, "client_id": client_id, "client_secret": client_secret}
    )
    if response.status_code >= 400:
        try:
            reason = response.json().get("error", "")
        except ValueError:
            reason = ""
        raise UpstreamError(
            f"{provider.name} refused the sign-in ({reason or response.status_code})",
            code=f"oauth_{reason or 'error'}",
        )
    return response.json()


def _store(connection: OAuthConnection, tokens: dict) -> None:
    connection.access_token_encrypted = encrypt(tokens["access_token"])
    if tokens.get("refresh_token"):
        connection.refresh_token_encrypted = encrypt(tokens["refresh_token"])
    connection.expires_at = now() + timedelta(seconds=int(tokens.get("expires_in", 3600)))


def connection_for(db: Session, user_id: uuid.UUID, provider: str | None = None) -> OAuthConnection:
    query = select(OAuthConnection).where(
        OAuthConnection.user_id == user_id, OAuthConnection.status == "connected"
    )
    if provider:
        query = query.where(OAuthConnection.provider == provider)
    connection = db.scalar(query.order_by(OAuthConnection.created_at).limit(1))
    if connection is None:
        raise Conflict(
            "Connect your Google or Microsoft account in Settings first", code="account_not_connected"
        )
    return connection


def access_token(db: Session, connection: OAuthConnection, http: httpx.Client) -> str:
    """A valid access token, refreshed when it is about to run out."""
    if connection.expires_at and connection.expires_at > now() + timedelta(seconds=90):
        return decrypt(connection.access_token_encrypted)
    if not connection.refresh_token_encrypted:
        connection.status = "expired"
        db.commit()
        raise Conflict(
            "Your account connection has expired. Connect it again in Settings.", code="account_not_connected"
        )
    try:
        tokens = _token_request(http, get_provider(connection.provider),
                                {"grant_type": "refresh_token", "refresh_token": decrypt(connection.refresh_token_encrypted)})  # fmt: skip
    except UpstreamError as exc:
        if exc.code == "oauth_invalid_grant":
            connection.status, connection.last_error = "expired", "Access was revoked or has expired"
            db.commit()
            raise Conflict(
                "Your account connection has expired. Connect it again in Settings.",
                code="account_not_connected",
            ) from exc
        raise
    _store(connection, tokens)
    db.commit()
    return tokens["access_token"]
