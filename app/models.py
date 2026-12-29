"""SQLAlchemy ORM models.

Schema rationale
----------------
The Excel payload itself is **not** shredded into one SQL row per cell -- that
would explode into millions of rows and make whole-sheet reads slow.  Instead:

* ``sheets.rows_json`` keeps the current state of every worksheet as a compact
  JSON matrix (``[[...], [...]]``).  Reading / exporting a sheet is a single
  row fetch, and the web editor can rewrite a sheet in one transaction.
* ``project_versions`` keeps an immutable ``.xlsx`` snapshot per version on
  disk, so history, download and restore stay cheap and lossless.
* ``change_logs`` keeps the audit trail (who / when / how / what changed) with
  a bounded detail payload so listing recent activity is an index-only scan.
* ``projects`` carries denormalised counters (``sheet_count`` / ``row_count`` /
  ``current_version_no``) so the project list never touches sheet payloads.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .permissions import expand_permissions


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no timezone support)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


# ---------------------------------------------------------------------------
# Users & permissions
# ---------------------------------------------------------------------------
class Role(Base):
    """A named bundle of permission codes.

    Permissions live in a JSON array instead of a join table: roles are a
    handful of rows, always read as a whole, so a join would only add cost.
    """

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    # System roles (``admin``) cannot be renamed, deleted or stripped of
    # permissions -- that guarantees an admin can never lock everybody out.
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    permissions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )

    users: Mapped[list["User"]] = relationship(back_populates="role")

    @property
    def permissions(self) -> list[str]:
        """Effective permissions: the stored codes closed over the implications.

        Closing on read as well as on write means a row written by an earlier
        release still grants the read permission that its write permission
        implies, e.g. ``project.edit`` alone yields ``project.view`` too.
        """
        return expand_permissions(str(p) for p in _loads(self.permissions_json, []))

    @permissions.setter
    def permissions(self, value: list[str]) -> None:
        self.permissions_json = _dumps(expand_permissions(str(p) for p in value))

    def has(self, permission: str) -> bool:
        return permission in self.permissions


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # The seeded ``admin`` account is protected against deletion / deactivation.
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    role_id: Mapped[int | None] = mapped_column(
        ForeignKey("roles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    role: Mapped[Role | None] = relationship(back_populates="users", lazy="joined")

    @property
    def permissions(self) -> list[str]:
        return self.role.permissions if self.role else []

    def has(self, permission: str) -> bool:
        return permission in self.permissions


class UserSession(Base):
    """The single active login session of an account.

    The random ``session_id`` is embedded in the JWT as its ``sid`` claim and
    compared on every authenticated request.  A new login replaces the row, so
    every token issued to an older device is rejected immediately; logging out
    deletes the row.
    """

    __tablename__ = "user_sessions"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Excel projects
# ---------------------------------------------------------------------------
class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_projects_owner_updated", "owner_id", "updated_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    current_version_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sheet_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    owner: Mapped[User] = relationship(lazy="joined")
    sheets: Mapped[list["Sheet"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Sheet.position",
        passive_deletes=True,
    )


class Sheet(Base):
    """Current state of one worksheet, stored as a compact JSON matrix."""

    __tablename__ = "sheets"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_sheets_project_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rows_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    col_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    project: Mapped[Project] = relationship(back_populates="sheets")

    @property
    def rows(self) -> list[list[Any]]:
        return _loads(self.rows_json, [])

    @rows.setter
    def rows(self, value: list[list[Any]]) -> None:
        self.rows_json = _dumps(value)
        self.row_count = len(value)
        self.col_count = max((len(r) for r in value), default=0)


class ProjectVersion(Base):
    """An immutable snapshot of the whole workbook."""

    __tablename__ = "project_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "version_no", name="uq_versions_project_no"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # initial | upload | web | restore
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )
    file_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sheet_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    change_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    creator: Mapped[User | None] = relationship(lazy="joined")


class ChangeLog(Base):
    """Audit trail entry: who changed what, and how."""

    __tablename__ = "change_logs"
    __table_args__ = (
        Index("ix_change_logs_project_created", "project_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_versions.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # web | upload | system
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    stats_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    changes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    change_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False, index=True
    )

    user: Mapped[User | None] = relationship(lazy="joined")
    #: The snapshot this entry produced. Loaded eagerly because every log list
    #: renders the uploaded file name, which only the version row stores.
    version: Mapped[ProjectVersion | None] = relationship(lazy="joined")

    @property
    def stats(self) -> dict[str, Any]:
        return _loads(self.stats_json, {})

    @stats.setter
    def stats(self, value: dict[str, Any]) -> None:
        self.stats_json = _dumps(value)

    @property
    def changes(self) -> list[dict[str, Any]]:
        return _loads(self.changes_json, [])

    @changes.setter
    def changes(self, value: list[dict[str, Any]]) -> None:
        self.changes_json = _dumps(value)
