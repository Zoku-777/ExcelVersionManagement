"""Read-only role and permission catalogue endpoints.

The three fixed roles are migrated and enforced by ``app/seed.py``; the write
endpoints are kept only to answer with a stable, translatable error code.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models, permissions, schemas
from ..database import get_db
from ..deps import api_error, get_current_user, require_permission
from ..serializers import permission_catalogue, role_to_dict

router = APIRouter(prefix="/api", tags=["roles"])


def _role_or_404(db: Session, role_id: int) -> models.Role:
    role = db.get(models.Role, role_id)
    if role is None:
        raise api_error(404, "role.not_found")
    return role


@router.get("/permissions")
def list_permissions(
    _: models.User = Depends(get_current_user),
) -> list[dict]:
    """The permission matrix, implication rules included.

    The profile page renders its permission chips from this payload, so the
    labels and grouping come from the same table the back end enforces.
    """
    return permission_catalogue()


@router.get("/roles")
def list_roles(
    _: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    roles = (
        db.query(models.Role)
        .order_by(models.Role.is_system.desc(), models.Role.id.asc())
        .all()
    )
    counts = dict(
        db.query(models.User.role_id, func.count(models.User.id))
        .group_by(models.User.role_id)
        .all()
    )
    result = []
    for role in roles:
        data = role_to_dict(role)
        data["user_count"] = counts.get(role.id, 0)
        result.append(data)
    return result


@router.post("/roles", status_code=201)
def create_role(
    payload: schemas.RoleCreate,
    _: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    # The simplified three-role model is fixed; custom role data from older
    # releases is migrated to one of the built-in roles on start-up.
    raise api_error(400, "role.fixed_roles_only")


@router.patch("/roles/{role_id}")
def update_role(
    role_id: int,
    payload: schemas.RoleUpdate,
    _: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    role = _role_or_404(db, role_id)
    if role.is_system:
        raise api_error(400, "role.system_locked")
    raise api_error(400, "role.fixed_roles_only")


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: int,
    _: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    role = _role_or_404(db, role_id)
    if role.is_system:
        raise api_error(400, "role.system_locked")
    raise api_error(400, "role.fixed_roles_only")
