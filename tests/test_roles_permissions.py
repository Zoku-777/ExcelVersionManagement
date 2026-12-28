"""Role CRUD and the permission guards built on top of it."""

from __future__ import annotations

from tests.conftest import create_project, create_role, create_user, role_id_by_name


def _bearer(client, username: str, password: str = "secret123") -> dict:
    token = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_default_roles_are_seeded(client, auth):
    roles = client.get("/api/roles", headers=auth).json()
    assert isinstance(roles, list)
    names = {role["name"] for role in roles}
    assert names == {"manager", "editor", "viewer"}
    # The retired `admin` role is gone — its rights live in `manager` alone.
    assert "admin" not in names
    manager = next(r for r in roles if r["name"] == "manager")
    assert manager["is_system"] is True
    assert len(manager["permissions"]) == 8
    assert manager["permissions"] == sorted(manager["permissions"])
    # The built-in account is the only user and it holds that role.
    assert manager["user_count"] == 1
    # System roles sort first.
    assert roles[0]["is_system"] is True
    assert roles[0]["name"] == "manager"


def test_legacy_admin_role_is_merged_into_manager():
    """An installation seeded with the old `admin` role is migrated on start-up."""
    from app import models
    from app.database import SessionLocal
    from app.seed import seed_database

    with SessionLocal() as db:
        manager = db.query(models.Role).filter(models.Role.name == "manager").one()
        legacy = models.Role(name="admin", description="legacy", is_system=True)
        legacy.permissions = ["user.view"]
        db.add(legacy)
        db.flush()
        account = db.query(models.User).order_by(models.User.id.asc()).first()
        account.role_id = legacy.id
        db.commit()
        account_id, manager_id = account.id, manager.id

        seed_database(db)

        assert "admin" not in {role.name for role in db.query(models.Role).all()}
        moved = db.get(models.User, account_id)
        assert moved.role_id == manager_id


def test_manager_can_manage_users_and_roles(client, auth):
    """``manager`` is not a read-only role — it administers users and roles."""
    manager_role = role_id_by_name(client, auth, "manager")
    create_user(client, auth, username="mgr01", role_id=manager_role)
    headers = _bearer(client, "mgr01")

    created_role = create_role(client, headers, "team-lead", ["project.view"])
    assert created_role["name"] == "team-lead"

    created_user = create_user(
        client, headers, username="mgr-made-01", role_id=created_role["id"]
    )
    assert created_user["role_name"] == "team-lead"
    assert client.get("/api/users", headers=headers).status_code == 200
    assert client.get("/api/roles", headers=headers).status_code == 200


def test_permission_catalogue_endpoint(client, auth):
    entries = client.get("/api/permissions", headers=auth).json()
    codes = {entry["code"] for entry in entries}
    assert codes == {
        "user.view",
        "user.edit",
        "project.view",
        "project.edit",
        "project.delete",
        "project.view_all",
        "project.edit_all",
        "project.delete_all",
    }
    assert {entry["group"] for entry in entries} == {"users", "projects", "scope"}
    # Capabilities on own projects, then the scopes that widen them.
    assert [entry["code"] for entry in entries] == [
        "user.view",
        "user.edit",
        "project.view",
        "project.edit",
        "project.delete",
        "project.view_all",
        "project.edit_all",
        "project.delete_all",
    ]


def test_catalogue_publishes_the_implication_rules(client, auth):
    """The browser role editor renders from the same rules the API enforces."""
    entries = {
        entry["code"]: entry
        for entry in client.get("/api/permissions", headers=auth).json()
    }
    assert entries["user.edit"]["implies"] == ["user.view"]
    assert entries["project.edit"]["implies"] == ["project.view"]
    assert entries["project.delete"]["implies"] == ["project.view"]
    assert entries["project.view_all"]["implies"] == ["project.view"]
    assert entries["project.edit_all"]["implies"] == [
        "project.edit",
        "project.view_all",
    ]
    assert entries["project.delete_all"]["implies"] == [
        "project.delete",
        "project.view_all",
    ]
    # Read access implies nothing.
    assert entries["project.view"]["implies"] == []


def test_create_role_stores_sorted_unique_permissions(client, auth):
    role = create_role(
        client,
        auth,
        "auditor",
        ["project.view_all", "project.view", "project.view"],
    )
    assert role["permissions"] == ["project.view", "project.view_all"]
    assert role["is_system"] is False


def test_create_role_rejects_unknown_permission(client, auth):
    response = client.post(
        "/api/roles",
        headers=auth,
        json={"name": "bogus", "permissions": ["not.a.permission"]},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "role.unknown_permission"
    assert detail["params"]["codes"] == "not.a.permission"


def test_create_role_rejects_duplicate_name(client, auth):
    create_role(client, auth, "auditor", [])
    clash = client.post("/api/roles", headers=auth, json={"name": "Auditor"})
    assert clash.status_code == 409
    assert clash.json()["detail"]["code"] == "role.name_taken"


def test_update_role_permissions(client, auth):
    role = create_role(client, auth, "temp", ["project.view"])
    response = client.patch(
        f"/api/roles/{role['id']}",
        headers=auth,
        json={
            "permissions": ["project.view", "project.edit"],
            "description": "updated",
        },
    )
    assert response.status_code == 200
    body = response.json()
    # Permission codes are stored in a stable, sorted and deduplicated order.
    assert body["permissions"] == ["project.edit", "project.view"]
    assert body["description"] == "updated"


def test_permissions_are_deduplicated(client, auth):
    role = create_role(
        client, auth, "dbl", ["project.view", "project.view", "project.view"]
    )
    assert role["permissions"] == ["project.view"]


def test_system_role_cannot_be_renamed_or_deleted(client, auth):
    """The single system role (``manager``) is fully locked."""
    role_id = role_id_by_name(client, auth, "manager")

    rename = client.patch(f"/api/roles/{role_id}", headers=auth, json={"name": "root"})
    assert rename.status_code == 400
    assert rename.json()["detail"]["code"] == "role.system_locked"

    respec = client.patch(
        f"/api/roles/{role_id}", headers=auth, json={"permissions": ["project.view"]}
    )
    assert respec.status_code == 400
    assert respec.json()["detail"]["code"] == "role.system_locked"

    delete = client.delete(f"/api/roles/{role_id}", headers=auth)
    assert delete.status_code == 400
    assert delete.json()["detail"]["code"] == "role.system_locked"

    roles = client.get("/api/roles", headers=auth).json()
    manager = next(r for r in roles if r["name"] == "manager")
    assert manager["is_system"] is True
    assert len(manager["permissions"]) == 8
    # System roles are listed first.
    assert roles[0]["name"] == "manager"


def test_seeded_non_system_roles_are_editable(client, auth):
    role_id = role_id_by_name(client, auth, "viewer")
    response = client.patch(
        f"/api/roles/{role_id}",
        headers=auth,
        json={"name": "readonly", "permissions": ["project.view", "project.view_all"]},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "readonly"
    assert client.delete(f"/api/roles/{role_id}", headers=auth).status_code == 200


def test_delete_role_in_use_is_refused(client, auth):
    role = create_role(client, auth, "auditor", ["project.view"])
    create_user(client, auth, username="audit01", role_id=role["id"])

    response = client.delete(f"/api/roles/{role['id']}", headers=auth)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "role.in_use"
    assert detail["params"]["count"] == 1


def test_delete_unused_custom_role(client, auth):
    role = create_role(client, auth, "auditor", ["project.view"])
    assert client.delete(f"/api/roles/{role['id']}", headers=auth).status_code == 200
    names = {r["name"] for r in client.get("/api/roles", headers=auth).json()}
    assert "auditor" not in names


def test_unknown_role_returns_404(client, auth):
    response = client.patch("/api/roles/9999", headers=auth, json={"description": "x"})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "role.not_found"


# ---------------------------------------------------------------------------
# Enforcement
# ---------------------------------------------------------------------------
def test_viewer_role_cannot_reach_user_management(client, auth):
    role_id = role_id_by_name(client, auth, "viewer")
    create_user(client, auth, username="viewer01", role_id=role_id)
    headers = _bearer(client, "viewer01")

    listing = client.get("/api/users", headers=headers)
    assert listing.status_code == 403
    assert listing.json()["detail"]["code"] == "perm.denied"

    # The lightweight owner dropdown only needs project.view, because it backs
    # the "owned by" filter of the project list.
    options = client.get("/api/users/options", headers=headers)
    assert options.status_code == 200
    assert {"id", "username", "display_name"} == set(options.json()[0])

    # Reading the role/permission catalogue only needs a session, because the UI
    # renders permission names for the signed-in user.
    assert client.get("/api/roles", headers=headers).status_code == 200
    assert client.get("/api/permissions", headers=headers).status_code == 200
    # Changing roles does require user management rights.
    created = client.post("/api/roles", headers=headers, json={"name": "nope"})
    assert created.status_code == 403
    assert created.json()["detail"]["code"] == "perm.denied"

    # ...but project viewing is granted by the viewer role.
    assert client.get("/api/projects", headers=headers).status_code == 200


def test_user_without_project_view_cannot_list_projects(client, auth):
    role = create_role(client, auth, "people-admin", ["user.view", "user.edit"])
    create_user(client, auth, username="hr01", role_id=role["id"])
    headers = _bearer(client, "hr01")

    assert client.get("/api/users", headers=headers).status_code == 200
    denied = client.get("/api/projects", headers=headers)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "perm.denied"
    # The owner dropdown is part of the project module, not the user module.
    assert client.get("/api/users/options", headers=headers).status_code == 403


def test_user_without_any_role_has_no_access(client, auth):
    """A legacy row without a role grants nothing at all.

    New accounts always receive a role (``manager`` by default), so the
    role-less state is produced directly in the database.
    """
    from app import models
    from app.database import SessionLocal

    created = create_user(client, auth, username="norole01")
    assert created["role_name"] == "manager"
    with SessionLocal() as db:
        user = db.get(models.User, created["id"])
        user.role_id = None
        db.commit()

    headers = _bearer(client, "norole01")
    assert client.get("/api/projects", headers=headers).status_code == 403
    assert client.get("/api/users", headers=headers).status_code == 403


def test_owner_scoped_visibility(client, auth):
    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="owner01", role_id=editor_role)
    create_user(client, auth, username="other01", role_id=editor_role)
    owner_headers = _bearer(client, "owner01")
    other_headers = _bearer(client, "other01")

    created = client.post(
        "/api/projects", headers=owner_headers, json={"name": "Private"}
    ).json()

    # A plain editor only sees its own projects.  Both the list and the detail
    # endpoints hide foreign projects; the detail endpoint answers 404 so that
    # the existence of a project is never leaked.
    assert client.get("/api/projects", headers=other_headers).json()["total"] == 0
    hidden = client.get(f"/api/projects/{created['id']}", headers=other_headers)
    assert hidden.status_code == 404
    assert hidden.json()["detail"]["code"] == "project.not_found"
    assert (
        client.get(
            f"/api/projects/{created['id']}/logs", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/projects/{created['id']}/export", headers=other_headers
        ).status_code
        == 404
    )

    # Someone with project.view_all sees everything.
    role = create_role(client, auth, "supervisor", ["project.view", "project.view_all"])
    create_user(client, auth, username="sup01", role_id=role["id"])
    sup_headers = _bearer(client, "sup01")

    assert client.get("/api/projects", headers=sup_headers).json()["total"] == 1
    visible = client.get(f"/api/projects/{created['id']}", headers=sup_headers)
    assert visible.status_code == 200
    # ...but viewing is not editing.
    assert visible.json()["can_edit"] is False
    denied = client.patch(
        f"/api/projects/{created['id']}", headers=sup_headers, json={"name": "x"}
    )
    # Without project.edit the project is not editable at all, which the API
    # reports as not-found (the same rule that hides foreign projects).
    assert denied.status_code == 404
    assert denied.json()["detail"]["code"] == "project.not_found"
    assert (
        client.delete(f"/api/projects/{created['id']}", headers=sup_headers).status_code
        == 404
    )
    # The owner may edit its own project.
    mine = client.get(f"/api/projects/{created['id']}", headers=owner_headers)
    assert mine.json()["can_edit"] is True


# ---------------------------------------------------------------------------
# Implication rules
# ---------------------------------------------------------------------------
# A role stores a flat list of codes, but the API closes it over the
# implications before saving, so an incoherent role ("edit but not view") is
# not expressible.  These tests pin the closure down.
def test_a_write_permission_brings_its_read_permission(client, auth):
    role = create_role(client, auth, "writer", ["project.edit"])
    assert role["permissions"] == ["project.edit", "project.view"]


def test_delete_does_not_imply_edit(client, auth):
    """Removing a project is not the same right as changing it."""
    role = create_role(client, auth, "remover", ["project.delete"])
    assert role["permissions"] == ["project.delete", "project.view"]
    assert "project.edit" not in role["permissions"]


def test_a_scope_permission_brings_the_matching_capability(client, auth):
    role = create_role(client, auth, "chief-editor", ["project.edit_all"])
    assert role["permissions"] == [
        "project.edit",
        "project.edit_all",
        "project.view",
        "project.view_all",
    ]


def test_user_management_implies_viewing_users(client, auth):
    role = create_role(client, auth, "people-ops", ["user.edit"])
    assert role["permissions"] == ["user.edit", "user.view"]


def test_implications_are_applied_when_a_role_is_updated(client, auth):
    role = create_role(client, auth, "shrink", ["project.view"])
    response = client.patch(
        f"/api/roles/{role['id']}",
        headers=auth,
        json={"permissions": ["project.delete_all"]},
    )
    assert response.status_code == 200
    assert response.json()["permissions"] == [
        "project.delete",
        "project.delete_all",
        "project.view",
        "project.view_all",
    ]


def test_expand_permissions_is_transitive_and_keeps_unknown_codes():
    from app import permissions

    # Two hops: delete_all -> view_all -> view.
    assert permissions.expand_permissions(["project.delete_all"]) == [
        "project.delete",
        "project.delete_all",
        "project.view",
        "project.view_all",
    ]
    assert permissions.expand_permissions(["project.view"]) == ["project.view"]
    # A code written by another release survives instead of silently vanishing.
    assert permissions.expand_permissions(["project.teleport"]) == ["project.teleport"]


def test_is_granted_by_other_marks_derived_permissions():
    from app import permissions

    assert permissions.is_granted_by_other(
        "project.view", ["project.edit", "project.view"]
    )
    assert not permissions.is_granted_by_other(
        "project.edit", ["project.edit", "project.view"]
    )
    assert not permissions.is_granted_by_other("project.view", ["project.view"])


# ---------------------------------------------------------------------------
# Delete is its own capability
# ---------------------------------------------------------------------------
def test_editor_can_delete_its_own_project(client, auth):
    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="ed01", role_id=editor_role)
    headers = _bearer(client, "ed01")

    project = create_project(client, headers, "Mine")
    detail = client.get(f"/api/projects/{project['id']}", headers=headers).json()
    assert detail["can_edit"] is True
    assert detail["can_delete"] is True
    assert (
        client.delete(f"/api/projects/{project['id']}", headers=headers).status_code
        == 200
    )


def test_a_moderator_can_delete_any_project_without_editing_it(client, auth):
    """``project.delete_all`` is the reason delete had to leave ``edit``."""
    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="own02", role_id=editor_role)
    owner_headers = _bearer(client, "own02")
    project = create_project(client, owner_headers, "Spam")

    moderator = create_role(
        client, auth, "moderator", ["project.view_all", "project.delete_all"]
    )
    create_user(client, auth, username="mod01", role_id=moderator["id"])
    mod_headers = _bearer(client, "mod01")

    detail = client.get(f"/api/projects/{project['id']}", headers=mod_headers).json()
    assert detail["can_delete"] is True
    assert detail["can_edit"] is False
    assert detail["can_delete"] is not detail["can_edit"]

    # The list agrees, and the scope code makes the project visible at all.
    listed = client.get("/api/projects", headers=mod_headers).json()["items"]
    assert [item["name"] for item in listed] == ["Spam"]
    assert listed[0]["can_delete"] is True
    assert listed[0]["can_edit"] is False

    # Changing it is still not allowed...
    renamed = client.patch(
        f"/api/projects/{project['id']}", headers=mod_headers, json={"name": "x"}
    )
    assert renamed.status_code == 404

    # ...but removing it is.
    assert (
        client.delete(f"/api/projects/{project['id']}", headers=mod_headers).status_code
        == 200
    )
    assert (
        client.get(f"/api/projects/{project['id']}", headers=owner_headers).status_code
        == 404
    )


def test_delete_stays_inside_its_own_scope(client, auth):
    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="ed02", role_id=editor_role)
    create_user(client, auth, username="ed03", role_id=editor_role)
    owner_headers = _bearer(client, "ed02")
    other_headers = _bearer(client, "ed03")

    project = create_project(client, owner_headers, "Private")
    # An editor whose rights stop at its own projects sees not-found, never 403.
    assert (
        client.delete(
            f"/api/projects/{project['id']}", headers=other_headers
        ).status_code
        == 404
    )


def test_manager_can_delete_a_project_it_does_not_own(client, auth):
    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="own04", role_id=editor_role)
    project = create_project(client, _bearer(client, "own04"), "Foreign")
    assert (
        client.delete(f"/api/projects/{project['id']}", headers=auth).status_code == 200
    )


# ---------------------------------------------------------------------------
# Seeded roles
# ---------------------------------------------------------------------------
def test_builtin_roles_keep_the_own_project_scope(client, auth):
    roles = {
        role["name"]: role for role in client.get("/api/roles", headers=auth).json()
    }
    assert roles["editor"]["permissions"] == [
        "project.delete",
        "project.edit",
        "project.view",
    ]
    assert roles["viewer"]["permissions"] == ["project.view"]
    # Nothing built-in reaches beyond the account's own projects except manager.
    for name in ("editor", "viewer"):
        assert not [
            code for code in roles[name]["permissions"] if code.endswith("_all")
        ]


def test_a_legacy_editor_role_is_upgraded_on_start_up():
    """Splitting delete out of edit must not quietly strip an existing right."""
    from app import models
    from app.database import SessionLocal
    from app.seed import seed_database

    with SessionLocal() as db:
        editor = db.query(models.Role).filter(models.Role.name == "editor").one()
        # What the previous release shipped: no delete anywhere.
        editor.permissions_json = '["project.edit", "project.view"]'
        db.commit()
        editor_id = editor.id

        seed_database(db)

        assert db.get(models.Role, editor_id).permissions == [
            "project.delete",
            "project.edit",
            "project.view",
        ]


def test_a_customised_builtin_role_is_left_alone():
    """Once an administrator edits a built-in role, it is theirs."""
    from app import models
    from app.database import SessionLocal
    from app.seed import seed_database

    with SessionLocal() as db:
        viewer = db.query(models.Role).filter(models.Role.name == "viewer").one()
        viewer.permissions = ["project.view", "project.view_all"]
        db.commit()
        viewer_id = viewer.id

        seed_database(db)

        assert db.get(models.Role, viewer_id).permissions == [
            "project.view",
            "project.view_all",
        ]
