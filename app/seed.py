"""First run bootstrap: default roles and the initial administrator account."""

from __future__ import annotations

import logging

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from . import config, models, permissions
from .security import hash_password

logger = logging.getLogger("evm.seed")


def seed_database(db: Session) -> None:
    _seed_roles(db)
    db.flush()
    _retire_admin_role(db)
    db.flush()
    _retire_custom_roles(db)
    db.flush()
    _seed_admin(db)
    db.commit()


def _seed_roles(db: Session) -> None:
    """Create and enforce the three fixed roles from the permission catalogue."""
    for spec in permissions.DEFAULT_ROLES:
        role = db.query(models.Role).filter(models.Role.name == spec["name"]).first()
        if role is None:
            role = models.Role(
                name=spec["name"],
                description=spec["description"],
                is_system=bool(spec["is_system"]),
            )
            role.permissions = list(spec["permissions"])
            db.add(role)
            logger.info("seeded role '%s'", spec["name"])
        else:
            # The simple role model is authoritative on every start-up: names,
            # descriptions, system flags and permissions always follow the spec.
            role.is_system = True
            role.description = spec["description"]
            role.permissions = list(spec["permissions"])


def _retire_custom_roles(db: Session) -> None:
    """Migrate users off custom roles and remove those roles.

    Existing installations may still contain role rows created by the earlier
    free-form permission editor.  Preserve the closest fixed capability level:
    user administrators become managers, project writers become editors, and
    everyone else becomes a viewer.
    """
    fixed = {
        role.name: role
        for role in db.query(models.Role)
        .filter(models.Role.name.in_(permissions.FIXED_ROLE_NAMES))
        .all()
    }
    if len(fixed) != len(permissions.FIXED_ROLE_NAMES):
        return

    for role in db.query(models.Role).all():
        if role.name in permissions.FIXED_ROLE_NAMES:
            continue
        if role.has(permissions.USER_EDIT):
            target = fixed[permissions.ADMIN_ROLE]
        elif any(
            role.has(code)
            for code in (
                permissions.PROJECT_EDIT,
                permissions.PROJECT_DELETE,
                permissions.PROJECT_EDIT_ALL,
                permissions.PROJECT_DELETE_ALL,
            )
        ):
            target = fixed[permissions.EDITOR_ROLE]
        else:
            target = fixed[permissions.VIEWER_ROLE]

        moved = (
            db.query(models.User).filter(models.User.role_id == role.id).count()
        )
        if moved:
            db.query(models.User).filter(models.User.role_id == role.id).update(
                {models.User.role_id: target.id}, synchronize_session=False
            )
        db.delete(role)
        logger.warning(
            "custom role '%s' retired — %d account(s) moved to '%s'",
            role.name,
            moved,
            target.name,
        )

    db.query(models.User).filter(models.User.role_id.is_(None)).update(
        {models.User.role_id: fixed[permissions.VIEWER_ROLE].id},
        synchronize_session=False,
    )


def _retire_admin_role(db: Session) -> None:
    """Merge the legacy ``admin`` role into ``manager`` and drop it.

    Early releases shipped a dedicated ``admin`` role next to ``manager`` even
    though the two were identical.  Users of the retired role keep their
    capabilities by being moved onto ``manager`` first, so the role can be
    deleted without hitting the foreign key.
    """
    legacy = (
        db.query(models.Role)
        .filter(func.lower(models.Role.name) == permissions.LEGACY_ADMIN_ROLE.lower())
        .first()
    )
    # Only the old seeded role is handled here; any other role with this name
    # is retired by _retire_custom_roles below.
    if legacy is None or not legacy.is_system:
        return

    replacement = (
        db.query(models.Role)
        .filter(models.Role.name == permissions.ADMIN_ROLE)
        .first()
    )
    moved = db.query(models.User).filter(models.User.role_id == legacy.id).count()
    if replacement is not None and moved:
        db.query(models.User).filter(models.User.role_id == legacy.id).update(
            {models.User.role_id: replacement.id}, synchronize_session=False
        )
    db.delete(legacy)
    logger.warning(
        "the 'admin' role was merged into '%s' — %d account(s) moved",
        permissions.ADMIN_ROLE,
        moved,
    )


def _seed_admin(db: Session) -> None:
    """Create — or repair — the built-in administrator account.

    The account name is fixed: it identifies the installation, so a legacy row
    is renamed instead of being duplicated.  Only the password can be changed
    afterwards (via ``POST /api/users/{id}/password``).
    """
    fixed_name = config.DEFAULT_ADMIN_USERNAME
    # The account always carries the built-in full-access role (``manager``).
    full_access_role = (
        db.query(models.Role)
        .filter(models.Role.name == permissions.ADMIN_ROLE)
        .first()
    )

    admin = (
        db.query(models.User)
        .filter(
            or_(
                func.lower(models.User.username) == fixed_name.lower(),
                func.lower(models.User.username)
                == permissions.LEGACY_ADMIN_USERNAME.lower(),
            )
        )
        .order_by(models.User.id.asc())
        .first()
    )

    if admin is None:
        admin = models.User(
            username=fixed_name,
            display_name="Administrator",
            email=None,
            password_hash=hash_password(config.DEFAULT_ADMIN_PASSWORD),
            is_active=True,
            is_system=True,
            role_id=full_access_role.id if full_access_role else None,
        )
        db.add(admin)
        logger.warning(
            "created default admin account '%s' (password from EVM_ADMIN_PASSWORD)",
            fixed_name,
        )
        return

    if admin.username != fixed_name:
        logger.warning(
            "the administrator account name is fixed — renaming '%s' to '%s'",
            admin.username,
            fixed_name,
        )
        admin.username = fixed_name
    admin.is_system = True
    admin.is_active = True
    if full_access_role is not None and admin.role_id != full_access_role.id:
        # Protected accounts cannot be re-assigned through the API, so this only
        # repairs rows written by an older release.
        admin.role_id = full_access_role.id
