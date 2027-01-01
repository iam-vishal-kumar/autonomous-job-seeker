"""Passwords, access tokens, MCP tokens and encryption of stored OAuth tokens."""

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import Unauthorized

ALGORITHM = "HS256"
ISSUER = "careersync"
_hasher = PasswordHasher()
# Verified against when the account does not exist, so both cases take the same time.
_DUMMY_HASH = _hasher.hash("careersync-timing-equaliser")


def now() -> datetime:
    return datetime.now(UTC)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, InvalidHashError):
        return False
    return password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def create_access_token(user_id: uuid.UUID, role: str) -> tuple[str, int]:
    settings = get_settings()
    lifetime = timedelta(minutes=settings.access_token_minutes)
    issued = now()
    token = jwt.encode(
        {
            "iss": ISSUER,
            "aud": "careersync-api",
            "sub": str(user_id),
            "role": role,
            "iat": issued,
            "exp": issued + lifetime,
            "jti": secrets.token_urlsafe(12),
        },
        settings.jwt_secret,
        algorithm=ALGORITHM,
    )
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITHM],
            audience="careersync-api",
            issuer=ISSUER,
            options={"require": ["exp", "sub", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("Your session is invalid or has expired") from exc


def new_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True)
class McpPrincipal:
    """Who an MCP call acts for, and what that caller may do."""

    user_id: uuid.UUID
    server: str
    scopes: frozenset[str] = field(default_factory=frozenset)
    run_id: uuid.UUID | None = None
    expires_at: int = 0


def create_mcp_token(
    user_id: uuid.UUID,
    server: str,
    scopes: set[str] | frozenset[str],
    *,
    run_id: uuid.UUID | None = None,
    minutes: int | None = None,
) -> str:
    settings = get_settings()
    issued = now()
    claims = {
        "iss": ISSUER,
        "aud": f"mcp:{server}",
        "sub": str(user_id),
        "scope": " ".join(sorted(scopes)),
        "iat": issued,
        "exp": issued + timedelta(minutes=minutes or settings.mcp_token_minutes),
    }
    if run_id:
        claims["run"] = str(run_id)
    return jwt.encode(claims, settings.mcp_token_secret, algorithm=ALGORITHM)


def decode_mcp_token(token: str, server: str) -> McpPrincipal:
    try:
        claims = jwt.decode(
            token,
            get_settings().mcp_token_secret,
            algorithms=[ALGORITHM],
            audience=f"mcp:{server}",
            issuer=ISSUER,
            options={"require": ["exp", "sub", "scope"]},
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("The MCP token is invalid, expired or was issued for another server") from exc
    return McpPrincipal(
        user_id=uuid.UUID(claims["sub"]),
        server=server,
        scopes=frozenset(claims["scope"].split()),
        run_id=uuid.UUID(claims["run"]) if claims.get("run") else None,
        expires_at=int(claims["exp"]),
    )


def _fernet() -> Fernet:
    digest = hashlib.sha256(get_settings().encryption_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise Unauthorized("Stored credentials cannot be decrypted; reconnect the account") from exc
