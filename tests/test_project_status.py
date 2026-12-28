"""``projects.status``: archiving a project really freezes it.

``active`` accepts new versions, ``archived`` keeps everything readable and
downloadable while rejecting every write with ``project.archived``.
"""

from __future__ import annotations

from tests.conftest import (
    SAMPLE_ROWS,
    create_project,
    make_workbook_bytes,
    upload_workbook,
)


def _import(client, headers, project_id, data=None):
    response = upload_workbook(
        client,
        headers,
        project_id,
        data or make_workbook_bytes({"Employees": SAMPLE_ROWS}),
    )
    assert response.status_code == 200, response.text
    return response.json()


def _archive(client, headers, project_id) -> dict:
    response = client.patch(
        f"/api/projects/{project_id}", headers=headers, json={"status": "archived"}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _ready_project(client, headers) -> tuple[dict, int]:
    """A project holding one sheet, plus that sheet's id."""
    project = create_project(client, headers, name="Freeze me")
    _import(client, headers, project["id"])
    detail = client.get(f"/api/projects/{project['id']}", headers=headers).json()
    assert detail["status"] == "active"
    assert detail["can_write"] is True
    return project, detail["sheets"][0]["id"]


def _assert_archived(response):
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "project.archived"


# ---------------------------------------------------------------------------
# The flag itself
# ---------------------------------------------------------------------------
def test_archive_keeps_permissions_but_removes_write(client, auth):
    project, _ = _ready_project(client, auth)
    body = _archive(client, auth, project["id"])

    # Archiving is not a permission change: the owner may still rename, delete
    # and re-activate the project, only the *data* becomes read-only.
    assert body["status"] == "archived"
    assert body["can_edit"] is True
    assert body["can_delete"] is True
    assert body["can_write"] is False

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert detail["status"] == "archived"
    assert detail["can_write"] is False


def test_reactivating_restores_writes(client, auth):
    project, _ = _ready_project(client, auth)
    _archive(client, auth, project["id"])

    body = client.patch(
        f"/api/projects/{project['id']}", headers=auth, json={"status": "active"}
    ).json()
    assert body["can_write"] is True

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert detail["can_write"] is True


def test_unknown_status_is_rejected(client, auth):
    project = create_project(client, auth)
    response = client.patch(
        f"/api/projects/{project['id']}", headers=auth, json={"status": "frozen"}
    )
    assert response.status_code == 422


def test_status_filter_narrows_the_project_list(client, auth):
    active = create_project(client, auth, name="Still running")
    frozen = create_project(client, auth, name="Put away")
    _archive(client, auth, frozen["id"])

    everything = client.get("/api/projects", headers=auth).json()
    assert everything["total"] == 2

    only_active = client.get("/api/projects?status=active", headers=auth).json()
    assert [item["id"] for item in only_active["items"]] == [active["id"]]

    only_archived = client.get("/api/projects?status=archived", headers=auth).json()
    assert [item["id"] for item in only_archived["items"]] == [frozen["id"]]
    assert only_archived["items"][0]["can_write"] is False

    assert client.get("/api/projects?status=gone", headers=auth).status_code == 422


# ---------------------------------------------------------------------------
# Every write is refused
# ---------------------------------------------------------------------------
def test_archived_project_refuses_version_producing_write(client, auth):
    project, sheet_id = _ready_project(client, auth)
    _archive(client, auth, project["id"])
    pid = project["id"]

    _assert_archived(
        upload_workbook(
            client, auth, pid, make_workbook_bytes({"Employees": SAMPLE_ROWS})
        )
    )
    _assert_archived(
        client.post(f"/api/projects/{pid}/sheets", headers=auth, json={"name": "New"})
    )
    _assert_archived(
        client.put(
            f"/api/projects/{pid}/sheets/{sheet_id}",
            headers=auth,
            json={"rows": [["ID"], [1]], "note": ""},
        )
    )
    _assert_archived(
        client.patch(
            f"/api/projects/{pid}/sheets/{sheet_id}",
            headers=auth,
            json={"name": "Renamed"},
        )
    )
    _assert_archived(
        client.delete(f"/api/projects/{pid}/sheets/{sheet_id}", headers=auth)
    )
    _assert_archived(
        client.post(
            f"/api/projects/{pid}/sheets/import",
            headers=auth,
            files={
                "file": (
                    "part.xlsx",
                    make_workbook_bytes({"Employees": SAMPLE_ROWS}),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            data={"mode": "replace", "sheet_id": str(sheet_id)},
        )
    )

    versions = client.get(f"/api/projects/{pid}/versions", headers=auth).json()
    _assert_archived(
        client.post(
            f"/api/projects/{pid}/versions/{versions['items'][0]['id']}/restore",
            headers=auth,
            json={"note": ""},
        )
    )

    # Nothing changed: one version, one sheet, still called ``Employees``.
    detail = client.get(f"/api/projects/{pid}", headers=auth).json()
    assert detail["current_version_no"] == 1
    assert [sheet["name"] for sheet in detail["sheets"]] == ["Employees"]
    assert detail["can_write"] is False


def test_archived_project_stays_readable_and_downloadable(client, auth):
    project, sheet_id = _ready_project(client, auth)
    versions = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()
    _archive(client, auth, project["id"])
    pid = project["id"]

    sheet = client.get(f"/api/projects/{pid}/sheets/{sheet_id}", headers=auth)
    assert sheet.status_code == 200
    body = sheet.json()
    assert body["rows"][1][1] == "Alice"
    # The grid also learns that it must not offer editing.
    assert body["can_edit"] is True
    assert body["can_write"] is False

    endpoints = [
        f"/api/projects/{pid}",
        f"/api/projects/{pid}/sheets",
        f"/api/projects/{pid}/export",
        f"/api/projects/{pid}/sheets/{sheet_id}/export",
        f"/api/projects/{pid}/versions",
        f"/api/projects/{pid}/versions/{versions['items'][0]['id']}/download",
        f"/api/projects/{pid}/logs",
        "/api/activity",
    ]
    for path in endpoints:
        response = client.get(path, headers=auth)
        assert response.status_code == 200, f"{path} -> {response.status_code}"
        assert response.status_code != 409


def test_archived_project_may_still_be_renamed_and_deleted(client, auth):
    project, _ = _ready_project(client, auth)
    _archive(client, auth, project["id"])

    renamed = client.patch(
        f"/api/projects/{project['id']}", headers=auth, json={"name": "Rebranded"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Rebranded"

    assert (
        client.delete(f"/api/projects/{project['id']}", headers=auth).status_code == 200
    )
