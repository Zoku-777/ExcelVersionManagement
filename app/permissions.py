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
#: of truth for the back end (:func:`expand_permissions`); the same structure is
#: served by ``GET /api/permissions`` and used by the profile page to render
#: permission chips, so the two can never drift apart.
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
        "label": "View users",
        "implies": [],
    },
    {
        "code": USER_EDIT,
        "group": "users",
        "label": "Manage users",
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

    Kept for the permission helpers and tests that inspect which codes are
    explicit versus inherited.
    """
    others = {str(entry) for entry in granted} - {code}
    return bool(others) and code in set(expand_permissions(others))


#: Fixed role names exposed by the simplified three-role model.
ADMIN_ROLE = "manager"
EDITOR_ROLE = "editor"
VIEWER_ROLE = "viewer"
FIXED_ROLE_NAMES = (ADMIN_ROLE, EDITOR_ROLE, VIEWER_ROLE)

#: Role assigned to newly created users when none is given explicitly.
DEFAULT_USER_ROLE = VIEWER_ROLE

#: Username the built-in administrator used before it became fixed.
LEGACY_ADMIN_USERNAME = "admin"

#: Role the administrator rights used to live in.  The ``admin`` and ``manager``
#: roles were always identical, so they were merged into
#: :data:`ADMIN_ROLE` and the seeder migrates users off the old name.
LEGACY_ADMIN_ROLE = "admin"

#: The three fixed roles of the simplified model.  All are system-managed and
#: rewritten from this table on every start-up; the UI no longer offers custom
#: role editing.
#:
#: * manager — system management plus every project permission;
#: * editor  — create, view, edit and delete every project;
#: * viewer  — view and download every project.
DEFAULT_ROLES: list[dict[str, Any]] = [
    {
        "name": "manager",
        "description": "Administrator — manages users and every project",
        "is_system": True,
        "permissions": list(ALL_PERMISSIONS),
    },
    {
        "name": "editor",
        "description": "Editor — creates, edits and deletes every project",
        "is_system": True,
        "permissions": [PROJECT_VIEW_ALL, PROJECT_EDIT_ALL, PROJECT_DELETE_ALL],
    },
    {
        "name": "viewer",
        "description": "Viewer — read-only access to every project",
        "is_system": True,
        "permissions": [PROJECT_VIEW_ALL],
    },
]
