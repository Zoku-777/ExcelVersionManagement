"""User CRUD."""

from __future__ import annotations

from tests.conftest import create_user, login, role_id_by_name


def test_list_users_includes_seeded_admin(client, auth):
    body = client.get("/api/users", headers=auth).json()
    assert body["total"] == 1
    admin = body["items"][0]
    assert admin["username"] == "admin"
    # The built-in account carries the full-access `manager` role.
    assert admin["role_name"] == "manager"
    assert admin["permissions"]


def test_create_user_hashes_password_and_assigns_role(client, auth):
    role_id = role_id_by_name(client, auth, "editor")
    created = create_user(
        client, auth, username="editor01", role_id=role_id, display_name="Editor One"
    )
    assert created["username"] == "editor01"
    assert created["display_name"] == "Editor One"
    assert created["role_name"] == "editor"
    assert created["is_system"] is False
    assert "password" not in created and "password_hash" not in created

    # The password is stored hashed and works for login.
    assert login(client, username="editor01", password="secret123").status_code == 200


def test_duplicate_username_is_rejected_case_insensitively(client, auth):
    create_user(client, auth, username="dup01")
    clash = client.post(
        "/api/users", headers=auth, json={"username": "DUP01", "password": "secret123"}
    )
    assert clash.status_code == 409
    assert clash.json()["detail"]["code"] == "user.username_taken"


def test_username_pattern_and_password_length_are_validated(client, auth):
    bad_name = client.post(
        "/api/users",
        headers=auth,
        json={"username": "no spaces", "password": "secret123"},
    )
    assert bad_name.status_code == 422
    assert bad_name.json()["detail"]["params"]["field"] == "username"

    bad_pw = client.post(
        "/api/users", headers=auth, json={"username": "ok_name", "password": "123"}
    )
    assert bad_pw.status_code == 422
    assert bad_pw.json()["detail"]["params"]["field"] == "password"


def test_new_user_defaults_to_viewer_role_and_is_active(client, auth):
    created = create_user(client, auth, username="fresh01")
    assert created["role_name"] == "viewer"
    assert created["is_active"] is True
    assert created["is_system"] is False


def test_username_cannot_be_changed(client, auth):
    created = create_user(client, auth, username="lock01")
    response = client.patch(
        f"/api/users/{created['id']}", headers=auth, json={"username": "renamed01"}
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "user.username_locked"

    # Echoing back the current name is a harmless no-op.
    same = client.patch(
        f"/api/users/{created['id']}", headers=auth, json={"username": "lock01"}
    )
    assert same.status_code == 200
    assert same.json()["username"] == "lock01"


def test_builtin_admin_username_is_fixed(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    assert me["is_system"] is True
    response = client.patch(
        f"/api/users/{me['id']}", headers=auth, json={"username": "root"}
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "user.username_locked"


def test_active_state_can_be_toggled_from_the_list(client, auth):
    created = create_user(client, auth, username="toggle01")
    off = client.patch(
        f"/api/users/{created['id']}", headers=auth, json={"is_active": False}
    )
    assert off.status_code == 200
    assert off.json()["is_active"] is False

    on = client.patch(
        f"/api/users/{created['id']}", headers=auth, json={"is_active": True}
    )
    assert on.status_code == 200
    assert on.json()["is_active"] is True
    assert login(client, username="toggle01", password="secret123").status_code == 200


def test_unknown_role_on_create_returns_400(client, auth):
    response = client.post(
        "/api/users",
        headers=auth,
        json={"username": "someone", "password": "secret123", "role_id": 9999},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "role.not_found"


def test_update_user_profile_fields(client, auth):
    created = create_user(client, auth, username="upd01")
    response = client.patch(
        f"/api/users/{created['id']}",
        headers=auth,
        json={"display_name": "Renamed", "email": "renamed@example.com"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["display_name"] == "Renamed"
    assert body["email"] == "renamed@example.com"


def test_update_user_can_clear_email_with_null(client, auth):
    created = create_user(client, auth, username="clear01")
    set_email = client.patch(
        f"/api/users/{created['id']}",
        headers=auth,
        json={"email": "clear@example.com"},
    )
    assert set_email.json()["email"] == "clear@example.com"

    cleared = client.patch(
        f"/api/users/{created['id']}",
        headers=auth,
        json={"email": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["email"] is None

    # Omitting the field must leave a stored email untouched.
    client.patch(
        f"/api/users/{created['id']}", headers=auth, json={"email": "keep@example.com"}
    )
    untouched = client.patch(
        f"/api/users/{created['id']}",
        headers=auth,
        json={"display_name": "Still stored"},
    )
    assert untouched.json()["email"] == "keep@example.com"


def test_reset_password(client, auth):
    created = create_user(client, auth, username="reset01")
    response = client.post(
        f"/api/users/{created['id']}/password",
        headers=auth,
        json={"new_password": "reset-pass-123"},
    )
    assert response.status_code == 200
    assert login(client, username="reset01", password="secret123").status_code == 401
    assert (
        login(client, username="reset01", password="reset-pass-123").status_code == 200
    )


def test_admin_password_reset_invalidates_existing_tokens(client, auth):
    created = create_user(client, auth, username="reset02")
    token = login(client, username="reset02", password="secret123").json()["access_token"]
    user_headers = {"Authorization": f"Bearer {token}"}

    reset = client.post(
        f"/api/users/{created['id']}/password",
        headers=auth,
        json={"new_password": "reset-pass-456"},
    )
    assert reset.status_code == 200
    assert client.get("/api/auth/me", headers=user_headers).status_code == 401
    assert login(client, username="reset02", password="secret123").status_code == 401
    assert (
        login(client, username="reset02", password="reset-pass-456").status_code == 200
    )


def test_cannot_disable_or_delete_self(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    # A second administrator so the "self" guard is what triggers, not the
    # system-account guard.
    manager_role = role_id_by_name(client, auth, "manager")
    create_user(client, auth, username="admin2", role_id=manager_role)
    other = client.get("/api/users", headers=auth).json()["items"]
    second = next(u for u in other if u["username"] == "admin2")

    second_headers = {
        "Authorization": "Bearer "
        + login(client, username="admin2", password="secret123").json()["access_token"]
    }
    assert (
        client.patch(
            f"/api/users/{second['id']}",
            headers=second_headers,
            json={"is_active": False},
        ).status_code
        == 400
    )
    assert (
        client.delete(f"/api/users/{second['id']}", headers=second_headers).status_code
        == 400
    )
    assert me["id"] != second["id"]


def test_delete_user_with_projects_is_refused(client, auth):
    role_id = role_id_by_name(client, auth, "editor")
    owner = create_user(client, auth, username="owner02", role_id=role_id)
    headers = {
        "Authorization": "Bearer "
        + login(client, username="owner02", password="secret123").json()["access_token"]
    }
    client.post("/api/projects", headers=headers, json={"name": "Owned"})

    response = client.delete(f"/api/users/{owner['id']}", headers=auth)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "user.has_projects"


def test_delete_user_without_projects(client, auth):
    created = create_user(client, auth, username="gone01")
    assert client.delete(f"/api/users/{created['id']}", headers=auth).status_code == 200
    assert client.get(f"/api/users/{created['id']}", headers=auth).status_code == 404


def test_user_search_and_filters(client, auth):
    role_id = role_id_by_name(client, auth, "viewer")
    create_user(
        client, auth, username="search01", role_id=role_id, display_name="Findable"
    )
    create_user(client, auth, username="search02")

    by_name = client.get("/api/users?q=findable", headers=auth).json()
    assert by_name["total"] == 1
    assert by_name["items"][0]["username"] == "search01"

    by_role = client.get(f"/api/users?role_id={role_id}", headers=auth).json()
    assert by_role["total"] == 2

    active = client.get("/api/users?is_active=true", headers=auth).json()
    assert active["total"] == 3


def test_user_options_requires_only_project_view(client, auth):
    role_id = role_id_by_name(client, auth, "viewer")
    create_user(client, auth, username="viewonly", role_id=role_id)
    headers = {
        "Authorization": "Bearer "
        + login(client, username="viewonly", password="secret123").json()[
            "access_token"
        ]
    }
    options = client.get("/api/users/options", headers=headers)
    assert options.status_code == 200
    assert {option["username"] for option in options.json()} >= {"admin", "viewonly"}


def test_unknown_user_returns_404(client, auth):
    response = client.get("/api/users/4242", headers=auth)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "user.not_found"
