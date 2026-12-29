"""Authentication, session and password endpoints."""

from __future__ import annotations

from tests.conftest import ADMIN_PASSWORD, ADMIN_USERNAME, create_user, login


def test_health_is_public(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_meta_exposes_permission_catalogue(client):
    body = client.get("/api/meta").json()
    codes = {entry["code"] for entry in body["permissions"]}
    assert "user.edit" in codes
    assert "project.edit_all" in codes
    assert "project.delete_all" in codes
    assert body["max_upload_mb"] > 0


def test_login_success_returns_token_and_user(client):
    body = login(client).json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["expires_in"] > 0
    assert body["user"]["username"] == ADMIN_USERNAME
    assert body["user"]["is_system"] is True
    assert "password_hash" not in body["user"]


def test_login_rejects_bad_credentials(client):
    response = login(client, password="nope")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "auth.invalid_credentials"


def test_login_username_is_case_insensitive(client):
    """The fixed ``Admin`` account is reachable however it is typed."""
    for spelling in (ADMIN_USERNAME.upper(), ADMIN_USERNAME.title()):
        assert login(client, username=spelling).status_code == 200


def test_login_rejects_unknown_user(client):
    response = login(client, username="ghost")
    assert response.status_code == 401


def test_login_validation_error_shape(client):
    response = client.post("/api/auth/login", json={"username": ""})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "validation.error"
    assert detail["params"]["field"]


def test_me_requires_authentication(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401


def test_me_rejects_garbage_token(client):
    response = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "auth.invalid_token"


def test_me_returns_current_user(client, auth):
    body = client.get("/api/auth/me", headers=auth).json()
    assert body["username"] == ADMIN_USERNAME
    assert "project.edit_all" in body["permissions"]


def test_second_login_replaces_the_previous_session(client, auth):
    create_user(client, auth, username="single01")
    first = login(client, username="single01", password="secret123").json()[
        "access_token"
    ]
    second = login(client, username="single01", password="secret123").json()[
        "access_token"
    ]
    assert first != second

    old_session = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {first}"}
    )
    assert old_session.status_code == 401
    assert old_session.json()["detail"]["code"] == "auth.session_replaced"

    new_session = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {second}"}
    )
    assert new_session.status_code == 200
    assert new_session.json()["username"] == "single01"

    # Replacing one account's session must not affect another account.
    assert client.get("/api/auth/me", headers=auth).status_code == 200


def test_logout_revokes_the_current_session(client, auth):
    create_user(client, auth, username="signout01")
    token = login(client, username="signout01", password="secret123").json()[
        "access_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    after_logout = client.get("/api/auth/me", headers=headers)
    assert after_logout.status_code == 401
    assert after_logout.json()["detail"]["code"] == "auth.invalid_token"
    # The account can still sign in again afterwards.
    assert (
        login(client, username="signout01", password="secret123").status_code == 200
    )


def test_change_password_happy_path_and_login_with_new_password(client, auth):
    response = client.post(
        "/api/auth/change-password",
        headers=auth,
        json={"current_password": ADMIN_PASSWORD, "new_password": "brand-new-pass"},
    )
    assert response.status_code == 200

    assert login(client, password=ADMIN_PASSWORD).status_code == 401
    assert login(client, password="brand-new-pass").status_code == 200


def test_change_password_invalidates_old_tokens_and_returns_a_new_one(client, auth):
    response = client.post(
        "/api/auth/change-password",
        headers=auth,
        json={"current_password": ADMIN_PASSWORD, "new_password": "brand-new-pass"},
    )
    assert response.status_code == 200, response.text
    replacement = response.json()["access_token"]
    assert replacement

    old_token = client.get("/api/auth/me", headers=auth)
    assert old_token.status_code == 401
    assert old_token.json()["detail"]["code"] == "auth.invalid_token"

    fresh = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {replacement}"}
    )
    assert fresh.status_code == 200


def test_change_password_rejects_wrong_current_password(client, auth):
    response = client.post(
        "/api/auth/change-password",
        headers=auth,
        json={"current_password": "wrong", "new_password": "brand-new-pass"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "auth.wrong_password"
    # The original password must still work.
    assert login(client, password=ADMIN_PASSWORD).status_code == 200


def test_change_password_enforces_minimum_length(client, auth):
    response = client.post(
        "/api/auth/change-password",
        headers=auth,
        json={"current_password": ADMIN_PASSWORD, "new_password": "short"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["params"]["field"] == "new_password"


def test_disabled_account_cannot_log_in(client, auth):
    created = client.post(
        "/api/users",
        headers=auth,
        json={"username": "tobe_disabled", "password": "secret123"},
    ).json()
    response = client.patch(
        f"/api/users/{created['id']}", headers=auth, json={"is_active": False}
    )
    assert response.status_code == 200

    blocked = login(client, username="tobe_disabled", password="secret123")
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "auth.account_disabled"


def test_builtin_admin_cannot_be_disabled_or_demoted(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    disabled = client.patch(
        f"/api/users/{me['id']}", headers=auth, json={"is_active": False}
    )
    assert disabled.status_code == 400
    assert disabled.json()["detail"]["code"] == "user.protected"

    roles = client.get("/api/roles", headers=auth).json()
    viewer = next(r for r in roles if r["name"] == "viewer")
    demoted = client.patch(
        f"/api/users/{me['id']}", headers=auth, json={"role_id": viewer["id"]}
    )
    assert demoted.status_code == 400
    assert demoted.json()["detail"]["code"] == "user.protected"
    # The admin keeps working.
    assert login(client).status_code == 200


def test_unknown_route_returns_structured_404(client):
    response = client.get("/api/definitely-not-here")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "http.not_found"
