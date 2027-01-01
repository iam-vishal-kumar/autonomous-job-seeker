"""Sign-up, sign-in, sessions and account management."""

import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import get_settings
from app.core.errors import Conflict, Forbidden, NotFound, Unauthorized
from app.core.security import now
from app.models import RefreshToken, Resume, ResumeVersion, Role, User, UserProfile
from app.services import storage

# Two tabs can send the same refresh token at once. That is not theft.
REUSE_GRACE = timedelta(seconds=10)


def create_user(db: Session, email: str, password: str, full_name: str, role: Role = Role.USER) -> User:
    user = User(email=email.strip().lower(), password_hash=security.hash_password(password), full_name=full_name.strip(), role=role,
                profile=UserProfile())  # fmt: skip
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("An account with this email already exists", code="email_taken") from exc
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    # Takes the same time whether or not the account exists.
    valid = security.verify_password(password, user.password_hash if user else None)
    if user is None or not valid:
        raise Unauthorized("Wrong email or password", code="invalid_credentials")
    if not user.is_active:
        raise Forbidden("This account has been deactivated", code="account_inactive")
    if security.needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(password)
    user.last_login_at = now()
    return user


def open_session(db: Session, user: User, user_agent: str | None, family_id: uuid.UUID | None = None) -> str:
    raw, digest = security.new_refresh_token()
    db.add(RefreshToken(user_id=user.id, family_id=family_id or uuid.uuid4(), token_hash=digest, user_agent=(user_agent or "")[:300],
                        expires_at=now() + timedelta(days=get_settings().refresh_token_days)))  # fmt: skip
    db.flush()
    return raw


def _revoke_family(db: Session, family_id: uuid.UUID) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
               .values(revoked_at=now()))  # fmt: skip


def refresh_session(db: Session, raw: str | None, user_agent: str | None) -> tuple[User, str]:
    """Swap a refresh token for a new one. An old token showing up again means it was copied, so the whole
    session is closed."""
    expired = Unauthorized("Your session has ended. Sign in again.", code="session_expired")
    token = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == security.hash_token(raw or ""))
        .with_for_update()
    )
    if token is None or token.expires_at < now():
        raise expired
    if token.revoked_at:
        family_open = db.scalar(select(func.count(RefreshToken.id)).where(
            RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None)))  # fmt: skip
        if not family_open or now() - token.revoked_at > REUSE_GRACE:
            _revoke_family(db, token.family_id)
            db.commit()
            raise expired
    else:
        token.revoked_at = now()
    user = db.get(User, token.user_id)
    if not user.is_active:
        raise expired
    return user, open_session(db, user, user_agent, token.family_id)


def close_session(db: Session, raw: str | None) -> None:
    family = db.scalar(
        select(RefreshToken.family_id).where(RefreshToken.token_hash == security.hash_token(raw or ""))
    )
    if family:
        _revoke_family(db, family)


def close_all_sessions(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now())
    )


def _check_password(user: User, password: str) -> None:
    if not security.verify_password(password, user.password_hash):
        raise Forbidden("The current password is wrong", code="wrong_password")


def change_password(db: Session, user: User, current: str, new: str) -> None:
    _check_password(user, current)
    user.password_hash = security.hash_password(new)
    close_all_sessions(db, user.id)


def delete_account(db: Session, user: User, password: str) -> None:
    _check_password(user, password)
    files = list(
        db.scalars(
            select(ResumeVersion.file_key)
            .join(Resume)
            .where(Resume.user_id == user.id, ResumeVersion.file_key.is_not(None))
        )
    )
    db.delete(user)
    db.commit()
    for key in files:
        storage.remove(key)


def list_users(db: Session, q: str | None, page: int, page_size: int) -> tuple[list[User], int]:
    query, count = select(User), select(func.count(User.id))
    if q:
        condition = User.email.icontains(q, autoescape=True) | User.full_name.icontains(q, autoescape=True)
        query, count = query.where(condition), count.where(condition)
    rows = db.scalars(query.order_by(User.created_at.desc()).limit(page_size).offset((page - 1) * page_size))
    return list(rows), db.scalar(count) or 0


def set_active(db: Session, admin: User, user_id: uuid.UUID, active: bool) -> User:
    if user_id == admin.id:
        raise Conflict("You cannot deactivate your own account")
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    user.is_active = active
    if not active:
        close_all_sessions(db, user_id)
    return user
