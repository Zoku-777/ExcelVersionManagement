"""Shared FastAPI dependencies: authentication, permissions, project access."""

from __future__ import annotations

import hmac
from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from . import models, permissions
from .database import get_db
from .security import decode_access_token, verify_password_fingerprint

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token")


def api_error(
    status_code: int,
    code: str,
    message: str | None = None,
    **params: object,
) -> HTTPException:
    """Build an HTTPException carrying a machine readable error code.

    The front-end translates ``code`` through its i18n dictionary and falls
    back to ``message`` when a translation is missing.
    """
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message or code, "params": params},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    if credentials is None or not credentials.credentials:
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.not_authenticated")
    payload = decode_access_token(credentials.credentials)
    if not payload:
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.invalid_token")
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError):
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.invalid_token") from None
    user = db.get(models.User, user_id)
    if user is None:
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.not_authenticated")
    if not verify_password_fingerprint(user.password_hash, payload.get("pwd")):
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.invalid_token")
    session_id = payload.get("sid")
    session = db.get(models.UserSession, user.id)
    if not isinstance(session_id, str) or not session_id:
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.invalid_token")
    if session is None:
        # No active session: the account logged out or an administrator reset
        # its password.  A token copied from an older login is no longer valid.
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.invalid_token")
    if not hmac.compare_digest(session.session_id, session_id):
        raise api_error(status.HTTP_401_UNAUTHORIZED, "auth.session_replaced")
    if not user.is_active:
        raise api_error(status.HTTP_403_FORBIDDEN, "auth.account_disabled")
    return user


def require_permission(*required: str) -> Callable[[models.User], models.User]:
    """Dependency factory enforcing that the user owns *all* given permissions."""

    def dependency(user: models.User = Depends(get_current_user)) -> models.User:
        granted = set(user.permissions)
        missing = [p for p in required if p not in granted]
        if missing:
            raise api_error(
                status.HTTP_403_FORBIDDEN, "perm.denied", missing=",".join(missing)
            )
        return user

    return dependency


# ---------------------------------------------------------------------------
# Project level access
# ---------------------------------------------------------------------------
# Three independent capabilities, each with an own-project scope that every
# ``*_all`` code widens to "anyone".  ``project.delete`` deliberately does not
# require ``project.edit``: handing somebody the right to remove a project is
# not the same as letting them change it.
def can_view_project(user: models.User, project: models.Project) -> bool:
    """Read access.  ``project.edit_all`` / ``delete_all`` imply ``view_all``."""
    if not user.has(permissions.PROJECT_VIEW):
        return False
    return project.owner_id == user.id or user.has(permissions.PROJECT_VIEW_ALL)


def can_edit_project(user: models.User, project: models.Project) -> bool:
    if not user.has(permissions.PROJECT_EDIT):
        return False
    return project.owner_id == user.id or user.has(permissions.PROJECT_EDIT_ALL)


def can_delete_project(user: models.User, project: models.Project) -> bool:
    if not user.has(permissions.PROJECT_DELETE):
        return False
    return project.owner_id == user.id or user.has(permissions.PROJECT_DELETE_ALL)


#: ``projects.status`` values.  ``active`` accepts new versions, ``archived``
#: freezes the workbook: everything stays readable and downloadable, but no
#: endpoint may generate another version until the project is reactivated.
PROJECT_ACTIVE = "active"
PROJECT_ARCHIVED = "archived"


def is_project_writable(project: models.Project) -> bool:
    """Whether the project accepts new versions (i.e. is not archived)."""
    return project.status == PROJECT_ACTIVE


def ensure_project_writable(project: models.Project) -> None:
    """Reject any data change on an archived project.

    Called by every endpoint that would snapshot a new version, so archiving is
    enforced in one place instead of only being decorated in the UI.
    """
    if not is_project_writable(project):
        raise api_error(status.HTTP_409_CONFLICT, "project.archived")


def project_flags(user: models.User, project: models.Project) -> dict[str, bool]:
    """The three capability flags every project payload exposes.

    ``can_edit`` / ``can_delete`` follow the permission model, while
    ``can_write`` additionally requires the project to be active, which is what
    the data editor, the upload button and the restore button key off.
    """
    can_edit = can_edit_project(user, project)
    return {
        "can_edit": can_edit,
        "can_delete": can_delete_project(user, project),
        "can_write": can_edit and is_project_writable(project),
    }


#: ``action -> predicate`` used by :func:`get_project_for_user`.  An unknown
#: action is a programming error, so let the ``KeyError`` surface loudly
#: rather than silently granting access.
PROJECT_ACCESS_CHECKS: dict[str, Callable[[models.User, models.Project], bool]] = {
    "view": can_view_project,
    "edit": can_edit_project,
    "delete": can_delete_project,
}


def get_project_for_user(
    project_id: int,
    db: Session,
    user: models.User,
    *,
    action: str = "view",
) -> models.Project:
    project = db.get(models.Project, project_id)
    if project is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "project.not_found")
    if not PROJECT_ACCESS_CHECKS[action](user, project):
        # Do not leak existence of projects the user may not read.
        raise api_error(status.HTTP_404_NOT_FOUND, "project.not_found")
    return project
