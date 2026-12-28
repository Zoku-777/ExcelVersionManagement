"""Role and permission management endpoints."""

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


def _validate_permissions(codes: list[str]) -> list[str]:
    """Check the codes and return them closed over the implication rules.

    The closure is what makes the model coherent: sending ``project.edit``
    alone still stores ``project.view``, so a role can never end up able to
    change a project it is not allowed to open.
    """
    unknown = [c for c in codes if c not in permissions.ALL_PERMISSIONS]
    if unknown:
        raise api_error(400, "role.unknown_permission", codes=",".join(unknown))
    return permissions.expand_permissions(codes)


@router.get("/permissions")
def list_permissions(
    _: models.User = Depends(get_current_user),
) -> list[dict]:
    """The permission matrix, implication rules included.

    The role editor in the browser renders straight from this payload, so the
    live "ticking this also grants that" behaviour is driven by the same table
    the back end enforces.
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
    name = payload.name.strip()
    exists = (
        db.query(models.Role)
        .filter(func.lower(models.Role.name) == name.lower())
        .first()
    )
    if exists:
        raise api_error(409, "role.name_taken")

    role = models.Role(
        name=name, description=payload.description or "", is_system=False
    )
    role.permissions = _validate_permissions(payload.permissions)
    db.add(role)
    db.commit()
    db.refresh(role)
    return role_to_dict(role)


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

    if payload.name is not None:
        name = payload.name.strip()
        clash = (
            db.query(models.Role)
            .filter(
                func.lower(models.Role.name) == name.lower(), models.Role.id != role.id
            )
            .first()
        )
        if clash:
            raise api_error(409, "role.name_taken")
        role.name = name
    if payload.description is not None:
        role.description = payload.description
    if payload.permissions is not None:
        role.permissions = _validate_permissions(payload.permissions)

    db.commit()
    db.refresh(role)
    return role_to_dict(role)


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: int,
    _: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    role = _role_or_404(db, role_id)
    if role.is_system:
        raise api_error(400, "role.system_locked")
    in_use = db.query(models.User).filter(models.User.role_id == role.id).count()
    if in_use:
        raise api_error(409, "role.in_use", count=in_use)
    db.delete(role)
    db.commit()
    return {"ok": True}
