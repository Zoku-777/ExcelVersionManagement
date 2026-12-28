"""ORM -> JSON serialisers shared by the routers."""

from __future__ import annotations

from typing import Any

from . import models, permissions


def role_to_dict(role: models.Role) -> dict[str, Any]:
    return {
        "id": role.id,
        "name": role.name,
        "description": role.description,
        "is_system": role.is_system,
        "permissions": role.permissions,
        "user_count": len(role.users) if role.users is not None else None,
        "created_at": role.created_at,
    }


def user_to_dict(
    user: models.User, *, include_permissions: bool = True
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "is_active": user.is_active,
        "is_system": user.is_system,
        "role_id": user.role_id,
        "role_name": user.role.name if user.role else None,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "last_login_at": user.last_login_at,
    }
    if include_permissions:
        data["permissions"] = user.permissions
    return data


def permission_catalogue() -> list[dict[str, Any]]:
    """The permission matrix: code, display group and implication rules.

    ``implies`` is handed to the browser so the role editor can preview exactly
    what a tick will grant, using the same table the API enforces.
    """
    return list(permissions.PERMISSION_CATALOGUE)
