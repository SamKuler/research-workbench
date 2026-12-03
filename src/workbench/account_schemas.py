from typing import Annotated

from pydantic import BaseModel, Field, StrictBool

from .schemas import Input, Name, Password, Secret

Version = Annotated[int, Field(strict=True, ge=1)]
NewPassword = Annotated[str, Field(min_length=8, max_length=1024)]


class AccountPatch(Input):
    display_name: Name
    version: Version


class PasswordChange(Input):
    current_password: Password
    new_password: NewPassword


class UserStatusPatch(Input):
    disabled: StrictBool
    version: Version


class ResetPreview(Input):
    reset_token: Secret


class PasswordReset(ResetPreview):
    new_password: NewPassword


class Account(BaseModel):
    id: str
    username: str
    display_name: str
    is_admin: bool
    version: int
    last_login_at: str | None


class AdminUser(Account):
    disabled_at: str | None
    project_count: int


class Session(BaseModel):
    id: str
    created_at: str | None
    last_seen_at: str | None
    expires_at: str
    user_agent: str | None
    ip_address: str | None
    current: bool
