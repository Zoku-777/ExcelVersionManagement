"""User management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import models, permissions, schemas
from ..database import get_db
from ..deps import api_error, get_current_user, require_permission
from ..security import hash_password
from ..serializers import user_to_dict
from ..services import versioning

router = APIRouter(prefix="/api/users", tags=["users"])


def _get_user_or_404(db: Session, user_id: int) -> models.User:
    user = db.get(models.User, user_id)
    if user is None:
        raise api_error(404, "user.not_found")
    return user


def _assert_role_exists(db: Session, role_id: int | None) -> models.Role | None:
    if role_id is None:
        return None
    role = db.get(models.Role, role_id)
    if role is None:
        raise api_error(400, "role.not_found")
    return role


def _revoke_session(db: Session, user_id: int) -> None:
    """Forget the user's active login session, if any."""
    session = db.get(models.UserSession, user_id)
    if session is not None:
        db.delete(session)


def _role_for_new_user(db: Session, role_id: int | None) -> models.Role | None:
    """Resolve the role of a new user, falling back to the default role.

    New accounts are never left without a role: when the caller does not pick
    one explicitly the read-only ``viewer`` role is used.
    """
    role = _assert_role_exists(db, role_id)
    if role is not None:
        return role
    return (
        db.query(models.Role)
        .filter(models.Role.name == permissions.DEFAULT_USER_ROLE)
        .first()
    )


@router.get("")
def list_users(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    q: str | None = Query(None, max_length=128),
    role_id: int | None = Query(None),
    is_active: bool | None = Query(None),
    _: models.User = Depends(require_permission(permissions.USER_VIEW)),
    db: Session = Depends(get_db),
) -> dict:
    query = db.query(models.User)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                models.User.username.ilike(pattern),
                models.User.display_name.ilike(pattern),
                models.User.email.ilike(pattern),
            )
        )
    if role_id is not None:
        query = query.filter(models.User.role_id == role_id)
    if is_active is not None:
        query = query.filter(models.User.is_active.is_(is_active))

    total = query.count()
    items = (
        query.order_by(models.User.id.asc()).offset((page - 1) * size).limit(size).all()
    )
    return {
        "total": total,
        "page": page,
        "size": size,
        "items": [user_to_dict(u) for u in items],
    }


@router.get("/options")
def user_options(
    _: models.User = Depends(require_permission(permissions.PROJECT_VIEW)),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = (
        db.query(models.User.id, models.User.username, models.User.display_name)
        .order_by(models.User.username.asc())
        .all()
    )
    return [
        {"id": r.id, "username": r.username, "display_name": r.display_name}
        for r in rows
    ]


@router.post("", status_code=201)
def create_user(
    payload: schemas.UserCreate,
    _: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    username = payload.username.strip()
    exists = (
        db.query(models.User)
        .filter(func.lower(models.User.username) == username.lower())
        .first()
    )
    if exists:
        raise api_error(409, "user.username_taken")
    role = _role_for_new_user(db, payload.role_id)

    user = models.User(
        username=username,
        display_name=payload.display_name.strip(),
        email=(payload.email or None),
        password_hash=hash_password(payload.password),
        is_active=payload.is_active,
        role_id=role.id if role else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user_to_dict(user)


@router.get("/{user_id}")
def get_user(
    user_id: int,
    _: models.User = Depends(require_permission(permissions.USER_VIEW)),
    db: Session = Depends(get_db),
) -> dict:
    return user_to_dict(_get_user_or_404(db, user_id))


@router.patch("/{user_id}")
def update_user(
    user_id: int,
    payload: schemas.UserUpdate,
    current: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    user = _get_user_or_404(db, user_id)

    # Usernames are stable identifiers; in particular the built-in
    # administrator name is fixed and must never be renamed.
    if payload.username is not None and payload.username.strip() != user.username:
        raise api_error(400, "user.username_locked")

    if payload.role_id is not None:
        _assert_role_exists(db, payload.role_id)
        # The built-in admin must keep an admin-capable role, otherwise the
        # installation could be locked out of its own user management.
        if user.is_system and user.role_id != payload.role_id:
            raise api_error(400, "user.protected")
        user.role_id = payload.role_id

    if payload.display_name is not None:
        user.display_name = payload.display_name.strip()
    if "email" in payload.model_fields_set:
        user.email = payload.email or None

    if payload.is_active is not None and payload.is_active != user.is_active:
        if user.is_system and not payload.is_active:
            raise api_error(400, "user.protected")
        if user.id == current.id and not payload.is_active:
            raise api_error(400, "user.cannot_disable_self")
        user.is_active = payload.is_active
        if not user.is_active:
            # Reactivating the account must not silently revive an old token.
            _revoke_session(db, user.id)

    db.commit()
    db.refresh(user)
    return user_to_dict(user)


@router.post("/{user_id}/password")
def reset_password(
    user_id: int,
    payload: schemas.PasswordReset,
    _: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    user = _get_user_or_404(db, user_id)
    user.password_hash = hash_password(payload.new_password)
    _revoke_session(db, user.id)
    db.commit()
    return {"ok": True}


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    current: models.User = Depends(require_permission(permissions.USER_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    user = _get_user_or_404(db, user_id)
    if user.id == current.id:
        raise api_error(400, "user.cannot_delete_self")
    if user.is_system:
        raise api_error(400, "user.protected")

    owned = db.query(models.Project).filter(models.Project.owner_id == user.id).count()
    if owned:
        raise api_error(409, "user.has_projects", count=owned)

    _revoke_session(db, user.id)
    db.delete(user)
    db.commit()
    return {"ok": True}


@router.get("/{user_id}/projects")
def user_projects(
    user_id: int,
    current: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    if current.id != user_id and not current.has(permissions.USER_VIEW):
        raise api_error(403, "perm.denied")
    _get_user_or_404(db, user_id)
    rows = (
        db.query(models.Project)
        .filter(models.Project.owner_id == user_id)
        .order_by(models.Project.updated_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": p.id,
            "name": p.name,
            "current_version_no": p.current_version_no,
            "current_version_label": versioning.version_label(p.current_version_no),
            "updated_at": p.updated_at,
        }
        for p in rows
    ]
