import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, EmailStr, StringConstraints

from app.schemas.common import Input, Output, Text


def _strong(value: str) -> str:
    if value.isdigit() or value.isalpha():
        raise ValueError("use letters together with numbers or symbols")
    return value


Password = Annotated[
    str, StringConstraints(min_length=10, max_length=128, strip_whitespace=False), AfterValidator(_strong)
]
AnyPassword = Annotated[str, StringConstraints(min_length=1, max_length=128, strip_whitespace=False)]


class RegisterIn(Input):
    email: EmailStr
    password: Password
    full_name: Text


class LoginIn(Input):
    email: EmailStr
    password: AnyPassword


class UserOut(Output):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class SessionOut(Output):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    user: UserOut


class UserUpdate(Input):
    full_name: Text


class PasswordChange(Input):
    current_password: AnyPassword
    new_password: Password


class DeleteAccount(Input):
    password: AnyPassword


class ActiveIn(Input):
    is_active: bool
