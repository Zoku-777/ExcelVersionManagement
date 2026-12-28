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
    _upgrade_builtin_roles(db)
    db.flush()
    _retire_admin_role(db)
    db.flush()
    _seed_admin(db)
    db.commit()


def _seed_roles(db: Session) -> None:
    """Create the built-in roles and re-sync the system ones.

    ``manager`` is the only system role: its permission set always follows the
    catalogue, so the built-in ``Admin`` account can never lose its rights.
    """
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
        elif spec["is_system"]:
            # System roles must always grant everything.
            role.is_system = True
            role.permissions = list(permissions.ALL_PERMISSIONS)


def _upgrade_builtin_roles(db: Session) -> None:
    """Bring the built-in non-system roles up to the current specification.

    Splitting ``project.delete`` out of ``project.edit`` would otherwise take
    the ability to remove a project away from every existing editor.  A role is
    only touched while its stored permissions still match the set an earlier
    release shipped — the moment an administrator edits them, the row is theirs
    and is left alone.
    """
    for spec in permissions.DEFAULT_ROLES:
        if spec["is_system"]:
            continue
        legacy = permissions.LEGACY_ROLE_PERMISSIONS.get(spec["name"])
        if legacy is None:
            continue
        role = db.query(models.Role).filter(models.Role.name == spec["name"]).first()
        if role is None or role.is_system:
            continue
        if role.permissions != sorted(set(legacy)):
            continue
        wanted = sorted(set(spec["permissions"]))
        if role.permissions == wanted:
            continue
        role.permissions = wanted
        logger.warning(
            "role '%s' still carried the pre-%s permission set — upgraded to %s",
            role.name,
            "delete-split",
            ", ".join(wanted),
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
    # Only the seeded role is retired; a hand-made role of the same name is kept.
    if legacy is None or not legacy.is_system:
        return

    replacement = (
        db.query(models.Role)
        .filter(models.Role.name == permissions.DEFAULT_USER_ROLE)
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
        permissions.DEFAULT_USER_ROLE,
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
        .filter(models.Role.name == permissions.DEFAULT_USER_ROLE)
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
