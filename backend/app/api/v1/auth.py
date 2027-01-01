from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Response

from app.api.deps import Db, limit_auth, limit_session, same_origin
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import User
from app.schemas.accounts import LoginIn, RegisterIn, SessionOut, UserOut
from app.services import accounts

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(limit_auth), Depends(same_origin)])
COOKIE = "careersync_refresh"
PATH = "/api/v1/auth"
UserAgent = Annotated[str | None, Header()]
RefreshCookie = Annotated[str | None, Cookie(alias=COOKIE)]


def _session(response: Response, user: User, refresh: str) -> SessionOut:
    """The refresh token goes in a cookie that scripts cannot read; the short-lived access token in the body."""
    settings = get_settings()
    response.set_cookie(COOKIE, refresh, max_age=settings.refresh_token_days * 86_400, path=PATH, httponly=True,
                        secure=settings.cookie_secure, samesite="strict")  # fmt: skip
    response.headers["Cache-Control"] = "no-store"
    token, seconds = create_access_token(user.id, user.role)
    return SessionOut(access_token=token, expires_in=seconds, user=UserOut.model_validate(user))


@router.post("/register", status_code=201)
def register(body: RegisterIn, response: Response, db: Db, user_agent: UserAgent = None) -> SessionOut:
    user = accounts.create_user(db, body.email, body.password, body.full_name)
    return _session(response, user, accounts.open_session(db, user, user_agent))


@router.post("/login")
def login(body: LoginIn, response: Response, db: Db, user_agent: UserAgent = None) -> SessionOut:
    user = accounts.authenticate(db, body.email, body.password)
    return _session(response, user, accounts.open_session(db, user, user_agent))


@router.post("/logout", status_code=204)
def logout(response: Response, db: Db, refresh: RefreshCookie = None) -> None:
    accounts.close_session(db, refresh)
    response.delete_cookie(
        COOKIE, path=PATH, httponly=True, secure=get_settings().cookie_secure, samesite="strict"
    )


# Every page load refreshes, so this has its own, wider limit.
refresh_router = APIRouter(
    prefix="/auth", tags=["auth"], dependencies=[Depends(limit_session), Depends(same_origin)]
)


@refresh_router.post("/refresh")
def refresh(
    response: Response, db: Db, token: RefreshCookie = None, user_agent: UserAgent = None
) -> SessionOut:
    """Exchange the refresh cookie for a new access token. Each refresh token works once."""
    user, new_token = accounts.refresh_session(db, token, user_agent)
    return _session(response, user, new_token)
