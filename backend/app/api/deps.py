import uuid
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import AppError, Forbidden, Unauthorized
from app.core.redis import hit_rate_limit
from app.core.security import decode_access_token
from app.models import Role, User


def _session():
    with session_scope() as db:
        yield db


# Function scope: the transaction commits before the response is sent, so "saved" is never reported too early.
Db = Annotated[Session, Depends(_session, scope="function")]
_bearer = HTTPBearer(auto_error=False, description="Access token from POST /api/v1/auth/login")


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers and (real := request.headers.get("x-real-ip")):
        return real
    return request.client.host if request.client else "unknown"


def _limit(bucket: str, limit: int, window: int = 60) -> None:
    allowed, reset = hit_rate_limit(bucket, limit, window)
    if not allowed:
        raise RateLimited(f"Too many requests. Try again in {reset} seconds.", details={"retry_after": reset})


def limit_session(request: Request) -> None:
    """Refreshing happens on every page load, and many people can share one address."""
    _limit(f"session:{client_ip(request)}", get_settings().rate_limit_per_minute)


def limit_auth(request: Request) -> None:
    """Slows down password guessing and mass sign-up."""
    _limit(f"auth:{client_ip(request)}", get_settings().auth_rate_limit_per_minute)


def current_user(
    db: Db, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> User:
    if credentials is None:
        raise Unauthorized("Sign in to continue")
    claims = decode_access_token(credentials.credentials)
    user = db.get(User, uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise Unauthorized("Your session is invalid or has expired")
    _limit(f"user:{user.id}", get_settings().rate_limit_per_minute)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_admin(user: CurrentUser) -> User:
    if user.role != Role.ADMIN:
        raise Forbidden("Administrators only")
    return user


Admin = Annotated[User, Depends(require_admin)]


def limit_expensive(user: CurrentUser) -> None:
    """For routes that call Gemini or external sites."""
    _limit(f"expensive:{user.id}", 20)


def same_origin(request: Request) -> None:
    """Routes that rely on a cookie also check where the request came from."""
    origin = request.headers.get("origin")
    settings = get_settings()
    if origin and origin not in {*settings.cors_origins, settings.frontend_url, settings.public_api_url}:
        raise Forbidden("Request from an unknown origin", code="bad_origin")


Expensive = Depends(limit_expensive)
PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
