"""Pydantic request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=6, max_length=256)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    password: str = Field(min_length=6, max_length=256)
    display_name: str = Field(default="", max_length=128)
    email: str | None = Field(default=None, max_length=255)
    role_id: int | None = None
    is_active: bool = True


class UserUpdate(BaseModel):
    #: Accepted so that callers can echo the current name back, but a change is
    #: rejected with ``user.username_locked`` — usernames are stable.
    username: str | None = Field(
        default=None, min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$"
    )
    display_name: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    role_id: int | None = None
    is_active: bool | None = None


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=6, max_length=256)


class RoleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    description: str = Field(default="", max_length=255)
    permissions: list[str] = Field(default_factory=list)


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    permissions: list[str] | None = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    #: Optional comment for the ``project_created`` log entry.  Defaults to the
    #: description, which historically carried the same text.
    note: str | None = Field(default=None, max_length=1000)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: str | None = Field(default=None, pattern=r"^(active|archived)$")


class SheetSaveRequest(BaseModel):
    rows: list[list[Any]] = Field(default_factory=list)
    note: str = Field(default="", max_length=1000)
    base_revision: str | None = Field(default=None, max_length=64)


class SheetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class SheetRename(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class RestoreRequest(BaseModel):
    note: str = Field(default="", max_length=1000)


class Paginated(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total: int
    page: int
    size: int
    items: list[Any]


class Timestamped(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    created_at: datetime
    updated_at: datetime | None = None
