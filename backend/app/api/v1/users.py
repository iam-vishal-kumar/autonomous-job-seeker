import uuid

from fastapi import APIRouter, Response

from app.api.deps import Admin, CurrentUser, Db, PageNumber, PageSize
from app.api.v1.auth import COOKIE, PATH
from app.schemas.accounts import ActiveIn, DeleteAccount, PasswordChange, UserOut, UserUpdate
from app.schemas.common import Page
from app.services import accounts

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return user


@router.patch("/me")
def update_me(body: UserUpdate, user: CurrentUser) -> UserOut:
    user.full_name = body.full_name
    return user


@router.post("/me/password", status_code=204)
def change_password(body: PasswordChange, user: CurrentUser, db: Db, response: Response) -> None:
    """Changes the password and signs out every session, including this one."""
    accounts.change_password(db, user, body.current_password, body.new_password)
    response.delete_cookie(COOKIE, path=PATH)


@router.post("/me/sessions/close", status_code=204)
def close_sessions(user: CurrentUser, db: Db, response: Response) -> None:
    accounts.close_all_sessions(db, user.id)
    response.delete_cookie(COOKIE, path=PATH)


@router.post("/me/delete", status_code=204)
def delete_me(body: DeleteAccount, user: CurrentUser, db: Db, response: Response) -> None:
    """Deletes the account with all its data and files. Cannot be undone."""
    accounts.delete_account(db, user, body.password)
    response.delete_cookie(COOKIE, path=PATH)


@router.get("")
def list_users(
    _: Admin, db: Db, q: str | None = None, page: PageNumber = 1, page_size: PageSize = 20
) -> Page[UserOut]:
    rows, total = accounts.list_users(db, q, page, page_size)
    return Page(items=rows, total=total, page=page, page_size=page_size)


@router.patch("/{user_id}")
def set_active(user_id: uuid.UUID, body: ActiveIn, admin: Admin, db: Db) -> UserOut:
    return accounts.set_active(db, admin, user_id, body.is_active)
