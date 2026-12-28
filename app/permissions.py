"""Permission catalogue, implication rules and the default role definitions.

The catalogue has two axes:

* **capability** — what an account may do (``user.view``, ``project.edit`` …);
* **scope** — *whose* projects a capability applies to (the ``*_all`` codes).

A role stores a flat, sorted list of codes, which is always closed over
:data:`IMPLIED_PERMISSIONS` before it is stored or used.  That makes the
guarantee structural: a role can never hold a write permission without the
matching read permission, so the matrix shown on screen always describes what
the API actually grants.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# ---------------------------------------------------------------------------
# Users & roles
# ---------------------------------------------------------------------------
USER_VIEW = "user.view"
USER_EDIT = "user.edit"

# ---------------------------------------------------------------------------
# Projects: capabilities, applied to the projects the account owns
# ---------------------------------------------------------------------------
PROJECT_VIEW = "project.view"
PROJECT_EDIT = "project.edit"
PROJECT_DELETE = "project.delete"

# ---------------------------------------------------------------------------
# Projects: scope, widening a capability to projects owned by anyone
# ---------------------------------------------------------------------------
PROJECT_VIEW_ALL = "project.view_all"
PROJECT_EDIT_ALL = "project.edit_all"
PROJECT_DELETE_ALL = "project.delete_all"

#: Ordered catalogue used by the UI to render the permission matrix.
#:
#: ``implies`` lists what a code automatically grants.  It is the single source
#: of truth for the back end (:func:`expand_permissions`) *and* for the role
#: editor in the browser, which is served this exact structure by
#: ``GET /api/permissions`` — so the two can never drift apart.
#:
#: Two rules hold throughout, and the table below is a direct transcription:
#:
#: 1. a write capability grants its read capability;
#: 2. an "anyone" scope grants the matching own-scope capability plus
#:    ``project.view_all``.
PERMISSION_CATALOGUE: list[dict[str, Any]] = [
    {
        "code": USER_VIEW,
        "group": "users",
        "label": "View users and roles",
        "implies": [],
    },
    {
        "code": USER_EDIT,
        "group": "users",
        "label": "Manage users and roles",
        "implies": [USER_VIEW],
    },
    {
        "code": PROJECT_VIEW,
        "group": "projects",
        "label": "View projects",
        "implies": [],
    },
    {
        "code": PROJECT_EDIT,
        "group": "projects",
        "label": "Create and modify projects",
        "implies": [PROJECT_VIEW],
    },
    {
        "code": PROJECT_DELETE,
        "group": "projects",
        "label": "Delete projects",
        "implies": [PROJECT_VIEW],
    },
    {
        "code": PROJECT_VIEW_ALL,
        "group": "scope",
        "label": "View projects owned by anyone",
        "implies": [PROJECT_VIEW],
    },
    {
        "code": PROJECT_EDIT_ALL,
        "group": "scope",
        "label": "Create and modify projects owned by anyone",
        "implies": [PROJECT_EDIT, PROJECT_VIEW_ALL],
    },
    {
        "code": PROJECT_DELETE_ALL,
        "group": "scope",
        "label": "Delete projects owned by anyone",
        "implies": [PROJECT_DELETE, PROJECT_VIEW_ALL],
    },
]

ALL_PERMISSIONS: list[str] = [entry["code"] for entry in PERMISSION_CATALOGUE]

#: Direct implication graph, ``code -> what it grants``.
IMPLIED_PERMISSIONS: dict[str, tuple[str, ...]] = {
    entry["code"]: tuple(entry["implies"]) for entry in PERMISSION_CATALOGUE
}


def expand_permissions(codes: Iterable[str]) -> list[str]:
    """Return *codes* plus everything they imply, sorted and deduplicated.

    Unknown codes are kept verbatim: the catalogue may have shrunk since a role
    was written, and dropping entries would silently change what the role
    grants instead of surfacing the problem.
    """
    granted: set[str] = set()
    pending = [str(code) for code in codes]
    while pending:
        code = pending.pop()
        if code in granted:
            continue
        granted.add(code)
        pending.extend(IMPLIED_PERMISSIONS.get(code, ()))
    return sorted(granted)


def is_granted_by_other(code: str, granted: Iterable[str]) -> bool:
    """True when *code* is held only because some other code implies it.

    The role editor uses this to mark the checkboxes the user did not have to
    tick, so the difference between "chosen" and "came along" stays visible.
    """
    others = {str(entry) for entry in granted} - {code}
    return bool(others) and code in set(expand_permissions(others))


#: Role assigned to newly created users when none is given explicitly.  It is
#: also the role of the built-in ``Admin`` account.
DEFAULT_USER_ROLE = "manager"

#: Username the built-in administrator used before it became fixed.
LEGACY_ADMIN_USERNAME = "admin"

#: Role the administrator rights used to live in.  The ``admin`` and ``manager``
#: roles were always identical, so they were merged into
#: :data:`DEFAULT_USER_ROLE` and the seeder migrates users off the old name.
LEGACY_ADMIN_ROLE = "admin"

#: Roles seeded on first start-up.  ``manager`` is the only system role: it
#: always carries the full permission set and can neither be renamed nor
#: deleted, which is what keeps the built-in ``Admin`` account capable.
#:
#: ``editor`` and ``viewer`` deliberately stay in the own-project scope: they
#: get no ``*_all`` code, which is what "manages its own projects" means in the
#: permission model rather than in prose.
DEFAULT_ROLES: list[dict[str, Any]] = [
    {
        "name": "manager",
        "description": "Full access — manages users, roles and every project",
        "is_system": True,
        "permissions": list(ALL_PERMISSIONS),
    },
    {
        "name": "editor",
        "description": "Full access to their own projects",
        "is_system": False,
        "permissions": [PROJECT_VIEW, PROJECT_EDIT, PROJECT_DELETE],
    },
    {
        "name": "viewer",
        "description": "Read-only access to their own projects",
        "is_system": False,
        "permissions": [PROJECT_VIEW],
    },
]

#: Permission sets earlier releases shipped for the built-in non-system roles.
#:
#: Splitting ``project.delete`` out of ``project.edit`` would otherwise strip a
#: capability from every existing editor, so the seeder upgrades a built-in role
#: in place — but only while its stored set still matches the entry below, i.e.
#: while nobody has customised it.
LEGACY_ROLE_PERMISSIONS: dict[str, list[str]] = {
    "editor": [PROJECT_VIEW, PROJECT_EDIT],
    "viewer": [PROJECT_VIEW],
}
