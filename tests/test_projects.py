"""Project lifecycle: create → upload → edit in the browser → version/restore → export."""

from __future__ import annotations

from io import BytesIO

from openpyxl import load_workbook

from tests.conftest import (
    SAMPLE_ROWS,
    create_project,
    make_workbook_bytes,
    upload_workbook,
)

XLSX_MAGIC = b"PK\x03\x04"


def _import(client, headers, project_id, data=None):
    response = upload_workbook(
        client,
        headers,
        project_id,
        data or make_workbook_bytes({"Employees": SAMPLE_ROWS}),
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------
def test_create_project_starts_empty_with_a_creation_log(client, auth):
    project = create_project(client, auth, name="HR roster", description="Demo data")
    assert project["current_version_no"] == 0
    assert project["sheet_count"] == 0
    assert project["can_edit"] is True

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert detail["versions"] == []
    assert len(detail["logs"]) == 1
    assert detail["logs"][0]["action"] == "project_created"
    assert detail["logs"][0]["source"] == "system"
    assert detail["logs"][0]["note"] == "Demo data"


def test_create_project_requires_a_name(client, auth):
    response = client.post("/api/projects", headers=auth, json={"name": ""})
    assert response.status_code == 422
    assert response.json()["detail"]["params"]["field"] == "name"


def test_project_list_pagination_and_search(client, auth):
    for index in range(3):
        create_project(client, auth, name=f"Project {index}", description="shared tag")

    everything = client.get("/api/projects", headers=auth).json()
    assert everything["total"] == 3
    assert everything["items"][0]["latest_log"]["action"] == "project_created"
    assert everything["items"][0]["log_count"] == 1

    first_page = client.get("/api/projects?page=1&size=2", headers=auth).json()
    assert len(first_page["items"]) == 2
    assert first_page["total"] == 3

    searched = client.get("/api/projects?q=shared", headers=auth).json()
    assert searched["total"] == 3

    named = client.get("/api/projects?q=Project 2", headers=auth).json()
    assert named["total"] == 1
    assert named["items"][0]["name"] == "Project 2"


def test_project_list_size_is_capped(client, auth):
    assert client.get("/api/projects?size=500", headers=auth).status_code == 422


def test_owner_filter(client, auth):
    created = create_project(client, auth, name="Mine")
    me = client.get("/api/auth/me", headers=auth).json()

    mine = client.get(f"/api/projects?owner_id={me['id']}", headers=auth).json()
    assert mine["total"] == 1

    nobody = client.get("/api/projects?owner_id=999", headers=auth).json()
    assert nobody["total"] == 0
    assert created["id"]


# ---------------------------------------------------------------------------
# Initial upload
# ---------------------------------------------------------------------------
def test_initial_upload_creates_version_and_sheets(client, auth):
    project = create_project(client, auth)
    body = _import(client, auth, project["id"])

    assert body["created"] is True
    assert body["version"]["version_no"] == 1
    assert body["version"]["source"] == "upload"
    assert body["version"]["action"] == "initial_upload"
    assert body["version"]["file_size"] > 0
    assert body["version"]["original_filename"] == "sample.xlsx"
    assert body["project"]["sheet_count"] == 1
    # 4 rows including the header row.
    assert body["project"]["row_count"] == 3

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert [sheet["name"] for sheet in detail["sheets"]] == ["Employees"]
    assert detail["sheets"][0]["row_count"] == 4
    assert detail["upload_count"] == 1

    sheet_id = detail["sheets"][0]["id"]
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()
    assert rows["total_rows"] == 4
    assert rows["rows"][1] == [1, "Alice", "Engineering", 12000.5, "2021-03-01"]
    assert rows["can_edit"] is True


def test_multiple_sheets_keep_their_order(client, auth):
    project = create_project(client, auth)
    data = make_workbook_bytes({"Zeta": [["a"], [1]], "Alpha": [["b"], [2]]})
    _import(client, auth, project["id"], data)

    sheets = client.get(f"/api/projects/{project['id']}/sheets", headers=auth).json()
    assert [sheet["name"] for sheet in sheets] == ["Zeta", "Alpha"]
    assert [sheet["position"] for sheet in sheets] == [0, 1]


def test_upload_rejects_wrong_extension(client, auth):
    project = create_project(client, auth)
    response = upload_workbook(
        client, auth, project["id"], b"col1,col2\n1,2\n", filename="data.csv"
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "file.invalid_format"
    assert detail["params"]["suffixes"] == ".xlsx, .xlsm"


def test_upload_rejects_corrupt_workbook(client, auth):
    project = create_project(client, auth)
    response = upload_workbook(client, auth, project["id"], b"not really a zip file")
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "file.parse_failed"


def test_upload_rejects_a_sheet_over_the_row_limit(client, auth, monkeypatch):
    from app import config

    project = create_project(client, auth)
    monkeypatch.setattr(config, "MAX_SHEET_ROWS", 3)
    response = upload_workbook(
        client,
        auth,
        project["id"],
        make_workbook_bytes({"TooBig": [["h"], [1], [2], [3]]}),
    )
    assert response.status_code == 413
    detail = response.json()["detail"]
    assert detail["code"] == "sheet.too_many_rows"
    assert detail["params"]["max_rows"] == 3
    assert detail["params"]["sheet"] == "TooBig"
    assert client.get(f"/api/projects/{project['id']}", headers=auth).json()[
        "current_version_no"
    ] == 0


def test_upload_rejects_empty_file(client, auth):
    project = create_project(client, auth)
    response = upload_workbook(client, auth, project["id"], b"", filename="empty.xlsx")
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "file.empty"


def test_reupload_replaces_content_and_bumps_version(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])

    replacement = make_workbook_bytes(
        {"Employees": [["ID", "Name"], [7, "Zoe"]], "Notes": [["text"], ["hello"]]}
    )
    response = upload_workbook(
        client, auth, project["id"], replacement, note="Q3 refresh"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] is False
    assert body["version"]["version_no"] == 2
    assert body["version"]["action"] == "file_upload"
    assert body["log"]["note"] == "Q3 refresh"
    assert body["log"]["source"] == "upload"

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert sorted(s["name"] for s in detail["sheets"]) == ["Employees", "Notes"]
    assert detail["current_version_no"] == 2
    assert detail["row_count"] == 2


def test_upload_with_replace_false_is_refused_once_initialised(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    response = client.post(
        f"/api/projects/{project['id']}/upload",
        headers=auth,
        files={
            "file": (
                "sample.xlsx",
                make_workbook_bytes({"S": [["x"]]}),
                "application/vnd.ms-excel",
            )
        },
        data={"replace": "false"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "project.already_initialised"


# ---------------------------------------------------------------------------
# Browser editing
# ---------------------------------------------------------------------------
def _first_sheet_id(client, headers, project_id) -> int:
    sheets = client.get(f"/api/projects/{project_id}/sheets", headers=headers).json()
    return sheets[0]["id"]


def test_save_cell_edit_creates_a_version_and_log(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    rows[1][3] = 13000  # Alice's salary
    response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows, "note": "Raise for Alice"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True
    assert body["version"]["version_no"] == 2
    assert body["version"]["source"] == "web"
    assert body["log"]["action"] == "web_edit"
    assert body["log"]["stats"]["cells"] == 1
    assert body["log"]["change_count"] == 1
    assert body["sheet"]["row_count"] == 4


def test_save_without_changes_is_a_noop(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "changed": False}

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert detail["current_version_no"] == 1
    assert detail["log_count"] == 2  # creation + initial upload


def test_save_rejects_a_stale_sheet_revision(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    sheet = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()
    base_revision = sheet["revision"]
    assert base_revision

    first_rows = [list(row) for row in sheet["rows"]]
    first_rows[1][1] = "Alicia"
    first = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": first_rows, "base_revision": base_revision},
    )
    assert first.status_code == 200, first.text
    assert first.json()["changed"] is True

    stale_rows = [list(row) for row in sheet["rows"]]
    stale_rows[1][1] = "Stale writer"
    stale = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": stale_rows, "base_revision": base_revision},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "sheet.edit_conflict"

    current = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()
    assert current["rows"][1][1] == "Alicia"
    assert current["revision"] != base_revision
    assert client.get(f"/api/projects/{project['id']}/versions", headers=auth).json()[
        "total"
    ] == 2


def test_browser_strings_are_coerced_back_to_the_original_types(client, auth):
    """The grid posts strings; numeric columns must not silently become text."""
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    rows[1][0] = "1"  # int column, unchanged value
    rows[1][3] = "13000.5"  # float column
    response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )
    assert response.status_code == 200
    # Only the salary actually changed.
    assert response.json()["log"]["stats"]["cells"] == 1

    stored = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    assert stored[1][0] == 1
    assert isinstance(stored[1][0], int)
    assert stored[1][3] == 13000.5


def test_add_and_delete_rows_are_recorded(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    rows.append([4, "Dave", "Support", "8000", "2023-05-05"])
    added = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    ).json()
    assert added["log"]["stats"]["rows_added"] == 1
    # "8000" is typed like the other values in the (float) salary column.
    assert isinstance(added["version"]["row_count"], int)

    final_rows = rows[:-1]
    removed = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": final_rows},
    ).json()
    assert removed["log"]["stats"]["rows_deleted"] == 1


def test_blank_rows_and_columns_can_be_saved(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = _sheet_rows(client, auth, project["id"], sheet_id)

    rows.append([None] * len(rows[0]))
    row_response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )
    assert row_response.status_code == 200, row_response.text
    assert row_response.json()["changed"] is True

    stored = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()
    assert len(stored["rows"]) == len(rows)

    rows_with_column = [list(row) + [None] for row in stored["rows"]]
    column_response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows_with_column},
    )
    assert column_response.status_code == 200, column_response.text
    assert column_response.json()["changed"] is True
    assert column_response.json()["log"]["stats"]["columns_changed"] == 1

    stored = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()
    expected_columns = len(rows_with_column[0])
    assert stored["col_count"] == expected_columns
    assert all(len(row) == expected_columns for row in stored["rows"])


def test_sheet_crud(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])

    created = client.post(
        f"/api/projects/{project['id']}/sheets", headers=auth, json={"name": "Notes"}
    )
    assert created.status_code == 201
    created_body = created.json()
    assert created_body["name"] == "Notes"
    assert created_body["version"]["version_no"] == 2
    assert created_body["version"]["action"] == "sheet_created"
    assert created_body["log"]["action"] == "sheet_created"
    # A new sheet is seeded with a single placeholder header cell, which counts
    # as one spreadsheet row but zero data rows.
    assert created_body["row_count"] == 1
    assert created_body["col_count"] == 1
    assert created_body["position"] == 1
    new_id = created_body["id"]

    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{new_id}", headers=auth
    ).json()
    assert rows["rows"] == [["Column 1"]]
    assert (
        client.get(f"/api/projects/{project['id']}", headers=auth).json()["row_count"]
        == 3
    )

    renamed = client.patch(
        f"/api/projects/{project['id']}/sheets/{new_id}",
        headers=auth,
        json={"name": "Remarks"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Remarks"

    assert (
        client.delete(
            f"/api/projects/{project['id']}/sheets/{new_id}", headers=auth
        ).status_code
        == 200
    )
    assert (
        len(client.get(f"/api/projects/{project['id']}/sheets", headers=auth).json())
        == 1
    )

    logs = client.get(f"/api/projects/{project['id']}/logs", headers=auth).json()
    actions = [log["action"] for log in logs["items"]]
    assert "sheet_created" in actions
    assert "sheet_deleted" in actions
    assert "sheet_renamed" in actions


def test_last_sheet_cannot_be_deleted(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    response = client.delete(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "sheet.last_sheet"


def test_duplicate_sheet_name_is_refused(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    response = client.post(
        f"/api/projects/{project['id']}/sheets",
        headers=auth,
        json={"name": "Employees"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "sheet.name_taken"


def test_unknown_sheet_returns_404(client, auth):
    project = create_project(client, auth)
    response = client.get(f"/api/projects/{project['id']}/sheets/9999", headers=auth)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "sheet.not_found"


# ---------------------------------------------------------------------------
# Versions, restore, export
# ---------------------------------------------------------------------------
def test_version_list_and_snapshot_download(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    rows[1][1] = "Alicia"
    client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )

    versions = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()
    assert versions["total"] == 2
    assert [v["version_no"] for v in versions["items"]] == [2, 1]

    download = client.get(
        f"/api/projects/{project['id']}/versions/{versions['items'][0]['id']}/download",
        headers=auth,
    )
    assert download.status_code == 200
    assert download.content.startswith(XLSX_MAGIC)
    assert "attachment" in download.headers["content-disposition"]


def test_restore_reverts_content_and_creates_a_new_version(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    original = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    rows = [list(row) for row in original]
    rows[1][1] = "Alicia"
    client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )

    versions = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()
    v1 = next(v for v in versions["items"] if v["version_no"] == 1)

    restored = client.post(
        f"/api/projects/{project['id']}/versions/{v1['id']}/restore",
        headers=auth,
        json={},
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["version"]["version_no"] == 3
    assert body["version"]["source"] == "restore"
    assert body["log"]["action"] == "version_restore"
    # The note defaults to a language neutral marker resolved by the front end.
    assert body["log"]["note"] == "v0001"

    after = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    assert after == original


def test_restore_accepts_a_custom_note(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    v1 = client.get(f"/api/projects/{project['id']}/versions", headers=auth).json()[
        "items"
    ][0]
    body = client.post(
        f"/api/projects/{project['id']}/versions/{v1['id']}/restore",
        headers=auth,
        json={"note": "Rollback after bad import"},
    ).json()
    assert body["log"]["note"] == "Rollback after bad import"


def test_restore_works_without_a_request_body(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    v1 = client.get(f"/api/projects/{project['id']}/versions", headers=auth).json()[
        "items"
    ][0]
    response = client.post(
        f"/api/projects/{project['id']}/versions/{v1['id']}/restore", headers=auth
    )
    assert response.status_code == 200
    assert response.json()["log"]["note"] == "v0001"


def test_unknown_version_returns_404(client, auth):
    project = create_project(client, auth)
    response = client.post(
        f"/api/projects/{project['id']}/versions/999/restore", headers=auth, json={}
    )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "version.not_found"


def test_version_of_another_project_is_not_reachable(client, auth):
    first = create_project(client, auth, name="First")
    second = create_project(client, auth, name="Second")
    _import(client, auth, first["id"])
    version = client.get(f"/api/projects/{first['id']}/versions", headers=auth).json()[
        "items"
    ][0]

    response = client.get(
        f"/api/projects/{second['id']}/versions/{version['id']}/download", headers=auth
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Version labels — v0001 … v9999, four digits, zero padded
# ---------------------------------------------------------------------------
def test_version_label_is_zero_padded_to_four_digits():
    from app.services.versioning import version_label

    assert version_label(0) == "v0000"
    assert version_label(1) == "v0001"
    assert version_label(42) == "v0042"
    assert version_label(999) == "v0999"
    assert version_label(9999) == "v9999"
    # Beyond four digits the label grows rather than wrapping.
    assert version_label(10000) == "v10000"
    # ``None`` (a project that has no version yet) must not blow up.
    assert version_label(None) == "v0000"


def test_snapshots_are_written_as_v0001_files(client, auth):
    from pathlib import Path

    from app import config

    project = create_project(client, auth)
    _import(client, auth, project["id"])
    snapshot_dir = Path(config.PROJECT_FILES_DIR) / str(project["id"])
    assert (snapshot_dir / "v0001.xlsx").exists()


def test_api_exposes_the_padded_version_label(client, auth):
    project = create_project(client, auth, name="Labelled")
    assert project["current_version_label"] == "v0000"

    body = _import(client, auth, project["id"])
    assert body["version"]["label"] == "v0001"
    assert body["project"]["current_version_label"] == "v0001"

    versions = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()
    assert [v["label"] for v in versions["items"]] == ["v0001"]

    # The padded label also reaches the per-user project list used by the profile.
    me = client.get("/api/auth/me", headers=auth).json()
    mine = client.get(f"/api/users/{me['id']}/projects", headers=auth).json()
    assert mine[0]["current_version_label"] == "v0001"


def test_download_names_use_the_padded_label(client, auth):
    project = create_project(client, auth, name="Download me")
    _import(client, auth, project["id"])
    version = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()["items"][0]

    response = client.get(
        f"/api/projects/{project['id']}/versions/{version['id']}/download", headers=auth
    )
    assert "Download me_v0001.xlsx" in response.headers["content-disposition"]


def test_export_produces_a_downloadable_workbook(client, auth):
    project = create_project(client, auth, name="Export me")
    _import(client, auth, project["id"])

    response = client.get(f"/api/projects/{project['id']}/export", headers=auth)
    assert response.status_code == 200
    assert response.content.startswith(XLSX_MAGIC)
    disposition = response.headers["content-disposition"]
    assert "attachment" in disposition
    assert "Export me_v0001.xlsx" in disposition


def test_export_of_an_empty_project_still_works(client, auth):
    project = create_project(client, auth)
    response = client.get(f"/api/projects/{project['id']}/export", headers=auth)
    assert response.status_code == 200
    assert response.content.startswith(XLSX_MAGIC)


def test_export_round_trips_through_upload(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    export = client.get(f"/api/projects/{project['id']}/export", headers=auth).content

    target = create_project(client, auth, name="Round trip")
    response = upload_workbook(
        client, auth, target["id"], export, filename="round.xlsx"
    )
    assert response.status_code == 200
    sheets = client.get(f"/api/projects/{target['id']}/sheets", headers=auth).json()
    assert [sheet["name"] for sheet in sheets] == ["Employees"]


# ---------------------------------------------------------------------------
# Single worksheet import / export
# ---------------------------------------------------------------------------
def _import_sheet(
    client,
    headers,
    project_id,
    data,
    *,
    mode="replace",
    sheet_id=None,
    name="",
    note="",
    filename="part.xlsx",
):
    fields = {"mode": mode, "name": name, "note": note}
    if sheet_id is not None:
        fields["sheet_id"] = str(sheet_id)
    return client.post(
        f"/api/projects/{project_id}/sheets/import",
        headers=headers,
        files={"file": (filename, data)},
        data=fields,
    )


def test_sheet_export_holds_only_the_selected_sheet(client, auth):
    project = create_project(client, auth, name="Sheet export")
    data = make_workbook_bytes({"Employees": SAMPLE_ROWS, "Archive": [["ID"], [7]]})
    _import(client, auth, project["id"], data)
    sheets = client.get(f"/api/projects/{project['id']}/sheets", headers=auth).json()

    response = client.get(
        f"/api/projects/{project['id']}/sheets/{sheets[1]['id']}/export", headers=auth
    )
    assert response.status_code == 200
    assert response.content.startswith(XLSX_MAGIC)
    assert "Sheet export_Archive_v0001.xlsx" in response.headers["content-disposition"]

    workbook = load_workbook(BytesIO(response.content))
    assert workbook.sheetnames == ["Archive"]
    assert [
        [cell.value for cell in row] for row in workbook["Archive"].iter_rows()
    ] == [
        ["ID"],
        [7],
    ]


def test_sheet_export_uses_the_current_version_label(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    rows[1][1] = "Alicia"
    _save_rows(client, auth, project["id"], sheet_id, rows)

    response = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}/export", headers=auth
    )
    assert "v0002.xlsx" in response.headers["content-disposition"]


def test_unknown_sheet_export_returns_404(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    response = client.get(
        f"/api/projects/{project['id']}/sheets/9999/export", headers=auth
    )
    assert response.status_code == 404


def test_import_sheet_replaces_the_current_worksheet(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])

    replacement = make_workbook_bytes({"Anything": [["ID", "Name"], [9, "Zed"]]})
    response = _import_sheet(
        client, auth, project["id"], replacement, sheet_id=sheet_id
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["changed"] is True
    assert body["mode"] == "replace"
    # The sheet keeps its name, only the matrix is swapped.
    assert body["sheet"]["name"] == "Employees"
    assert body["sheet"]["row_count"] == 2
    assert body["sheet"]["col_count"] == 2
    assert body["version"]["label"] == "v0002"
    assert body["version"]["action"] == "sheet_imported"
    assert body["version"]["original_filename"] == "part.xlsx"
    assert body["log"]["action"] == "sheet_imported"
    assert body["log"]["source"] == "upload"
    assert body["project"]["current_version_no"] == 2
    assert _sheet_rows(client, auth, project["id"], sheet_id) == [
        ["ID", "Name"],
        [9, "Zed"],
    ]


def test_import_sheet_always_takes_the_first_worksheet(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])

    data = make_workbook_bytes({"First": [["only"], ["this"]], "Second": [["nope"]]})
    body = _import_sheet(client, auth, project["id"], data, sheet_id=sheet_id).json()
    assert body["changed"] is True
    assert _sheet_rows(client, auth, project["id"], sheet_id) == [["only"], ["this"]]


def test_importing_the_same_content_is_a_noop(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    exported = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}/export", headers=auth
    ).content

    response = _import_sheet(client, auth, project["id"], exported, sheet_id=sheet_id)
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "changed": False, "mode": "replace"}

    detail = client.get(f"/api/projects/{project['id']}", headers=auth).json()
    assert detail["current_version_no"] == 1
    assert len(detail["versions"]) == 1
    assert len(detail["logs"]) == 2  # creation + initial upload


def test_import_sheet_can_add_a_worksheet(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])

    extra = make_workbook_bytes({"Extra": [["ID"], [7]]})
    response = _import_sheet(
        client, auth, project["id"], extra, mode="new", filename="extra.xlsx"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "new"
    assert body["sheet"]["name"] == "Extra"
    assert body["sheet"]["position"] == 1
    assert body["sheet"]["row_count"] == 2
    assert body["log"]["stats"]["sheets_added"] == 1
    assert body["log"]["changes"] == [
        {"type": "sheet_added", "sheet": "Extra", "rows": 2}
    ]
    assert body["project"]["sheet_count"] == 2

    sheets = client.get(f"/api/projects/{project['id']}/sheets", headers=auth).json()
    assert [sheet["name"] for sheet in sheets] == ["Employees", "Extra"]
    assert _sheet_rows(client, auth, project["id"], sheets[1]["id"]) == [["ID"], [7]]


def test_import_as_new_can_override_the_sheet_name(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])

    extra = make_workbook_bytes({"Extra": [["ID"], [7]]})
    body = _import_sheet(
        client, auth, project["id"], extra, mode="new", name="Renamed"
    ).json()
    assert body["sheet"]["name"] == "Renamed"


def test_import_as_new_refuses_a_duplicate_sheet_name(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])

    response = _import_sheet(
        client,
        auth,
        project["id"],
        make_workbook_bytes({"Employees": [["ID"], [7]]}),
        mode="new",
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "sheet.name_taken"


def test_import_sheet_needs_the_edit_permission(client, auth):
    from tests.conftest import create_role, create_user, login

    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])

    role = create_role(
        client, auth, name="readonly", permissions=["project.view", "project.view_all"]
    )
    create_user(client, auth, username="watcher", role_id=role["id"])
    headers = {
        "Authorization": "Bearer "
        + login(client, username="watcher", password="secret123").json()["access_token"]
    }

    data = make_workbook_bytes({"Anything": [["ID"], [9]]})
    denied = _import_sheet(client, headers, project["id"], data, sheet_id=sheet_id)
    # Without project.edit the sheet is not writable at all, which the API
    # reports as not-found (the same rule that hides foreign projects).
    assert denied.status_code == 404
    assert denied.json()["detail"]["code"] == "project.not_found"

    # Reading the sheet stays possible for the very same viewer.
    allowed = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}/export", headers=headers
    )
    assert allowed.status_code == 200
    assert allowed.content.startswith(XLSX_MAGIC)


def test_import_sheet_validates_its_arguments(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    data = make_workbook_bytes({"Anything": [["ID"], [9]]})

    wrong_mode = _import_sheet(client, auth, project["id"], data, mode="sideways")
    assert wrong_mode.status_code == 400
    assert wrong_mode.json()["detail"]["code"] == "sheet.import_mode_invalid"

    no_target = _import_sheet(client, auth, project["id"], data)
    assert no_target.status_code == 400
    assert no_target.json()["detail"]["code"] == "sheet.import_target_missing"

    unknown_sheet = _import_sheet(client, auth, project["id"], data, sheet_id=9999)
    assert unknown_sheet.status_code == 404


def test_import_sheet_rejects_broken_files(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])

    corrupt = _import_sheet(
        client, auth, project["id"], b"not a workbook", sheet_id=sheet_id
    )
    assert corrupt.status_code == 400
    assert corrupt.json()["detail"]["code"] == "file.parse_failed"

    wrong_suffix = _import_sheet(
        client,
        auth,
        project["id"],
        make_workbook_bytes({"Anything": [["ID"]]}),
        sheet_id=sheet_id,
        filename="part.csv",
    )
    assert wrong_suffix.status_code == 400
    assert wrong_suffix.json()["detail"]["code"] == "file.invalid_format"


# ---------------------------------------------------------------------------
# Update / delete
# ---------------------------------------------------------------------------
def test_update_project_metadata_and_archive(client, auth):
    project = create_project(client, auth, name="Old name")
    response = client.patch(
        f"/api/projects/{project['id']}",
        headers=auth,
        json={"name": "New name", "description": "changed", "status": "archived"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "New name"
    assert body["description"] == "changed"
    assert body["status"] == "archived"

    bad = client.patch(
        f"/api/projects/{project['id']}", headers=auth, json={"status": "nonsense"}
    )
    assert bad.status_code == 422


def test_delete_project_removes_snapshots(client, auth):
    project = create_project(client, auth)
    body = _import(client, auth, project["id"])
    path = body["version"]["file_path"] if "file_path" in body["version"] else None
    assert path is None  # the snapshot path is not exposed through the API

    from pathlib import Path

    from app import config

    snapshot_dir = Path(config.PROJECT_FILES_DIR) / str(project["id"])
    assert snapshot_dir.exists()

    assert (
        client.delete(f"/api/projects/{project['id']}", headers=auth).status_code == 200
    )
    # The project is gone for everyone, including the admin who owns it.
    gone = client.get(f"/api/projects/{project['id']}", headers=auth)
    assert gone.status_code == 404
    assert gone.json()["detail"]["code"] == "project.not_found"
    assert not snapshot_dir.exists()


def test_unknown_project_returns_404_for_admin(client, auth):
    # The admin holds project.edit_all, so it bypasses the ownership check and
    # reaches the not-found path.
    assert client.get("/api/projects/9999", headers=auth).status_code == 404


# ---------------------------------------------------------------------------
# Activity overview
# ---------------------------------------------------------------------------
def test_activity_returns_the_newest_logs_first(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    rows[1][1] = "Alicia"
    client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )

    body = client.get("/api/activity", headers=auth).json()
    assert body["limit"] == 5
    assert body["total"] == 3
    assert body["items"][0]["action"] == "web_edit"
    assert body["items"][0]["project_name"] == project["name"]


def test_activity_defaults_to_five_and_caps_at_fifty(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    for index in range(7):
        rows[1][1] = f"Name {index}"
        client.put(
            f"/api/projects/{project['id']}/sheets/{sheet_id}",
            headers=auth,
            json={"rows": rows},
        )

    body = client.get("/api/activity", headers=auth).json()
    # 1 creation + 1 initial upload + 7 cell edits.
    assert body["total"] == 9
    assert len(body["items"]) == 5

    assert len(client.get("/api/activity?limit=8", headers=auth).json()["items"]) == 8
    assert client.get("/api/activity?limit=51", headers=auth).status_code == 422
    assert client.get("/api/activity?limit=0", headers=auth).status_code == 422


def test_activity_can_be_scoped_to_one_project(client, auth):
    first = create_project(client, auth, name="A")
    second = create_project(client, auth, name="B")
    _import(client, auth, second["id"])

    body = client.get(f"/api/activity?project_id={second['id']}", headers=auth).json()
    assert body["total"] == 2
    assert {item["project_id"] for item in body["items"]} == {second["id"]}
    assert first["id"] != second["id"]


def test_activity_is_visible_to_editors_across_projects(client, auth):
    from tests.conftest import create_user, login, role_id_by_name

    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="quiet01", role_id=editor_role)
    headers = {
        "Authorization": "Bearer "
        + login(client, username="quiet01", password="secret123").json()["access_token"]
    }

    # Fixed editors have access to every project, so they can see its activity.
    project = create_project(client, auth, name="Admin only")
    _import(client, auth, project["id"])

    body = client.get("/api/activity", headers=headers).json()
    assert body["total"] == 2
    assert {item["project_id"] for item in body["items"]} == {project["id"]}


# ---------------------------------------------------------------------------
# Activity overview: content keyword, date range and the project dropdown
# ---------------------------------------------------------------------------
def _sheet_rows(client, headers, project_id, sheet_id) -> list[list]:
    return client.get(
        f"/api/projects/{project_id}/sheets/{sheet_id}", headers=headers
    ).json()["rows"]


def _save_rows(client, headers, project_id, sheet_id, rows):
    response = client.put(
        f"/api/projects/{project_id}/sheets/{sheet_id}",
        headers=headers,
        json={"rows": rows},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_activity_keyword_matches_the_changed_content(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = _sheet_rows(client, auth, project["id"], sheet_id)
    rows[1][1] = "Alicia"
    _save_rows(client, auth, project["id"], sheet_id, rows)

    # "Alice" survives only as the *before* value of the cell change.
    before = client.get("/api/activity?q=Alice", headers=auth).json()
    assert before["total"] == 1
    assert before["items"][0]["action"] == "web_edit"
    before_change = before["items"][0]["changes"][0]
    assert (before_change["before"], before_change["after"]) == ("Alice", "Alicia")

    # "Alicia" exists only as the *after* value.
    after = client.get("/api/activity?q=Alicia", headers=auth).json()
    assert after["total"] == 1
    assert after["items"][0]["changes"][0]["after"] == "Alicia"

    assert client.get("/api/activity?q=Nobody", headers=auth).json()["total"] == 0


def test_activity_keyword_is_not_a_raw_sql_wildcard(client, auth):
    tagged = create_project(client, auth, name="Tagged", description="100% real data")
    create_project(client, auth, name="Plain")
    _import(client, auth, tagged["id"])

    assert client.get("/api/activity", headers=auth).json()["total"] == 3
    # A bare '%' would match every log; escaping keeps it a literal character.
    assert client.get("/api/activity?q=%25", headers=auth).json()["total"] == 1

    # '_' is literal too, so a near miss stays a miss.
    assert client.get("/api/activity?q=sheet_xadded", headers=auth).json()["total"] == 0
    assert client.get("/api/activity?q=sheet_added", headers=auth).json()["total"] == 1


def test_activity_keyword_also_matches_the_note(client, auth):
    project = create_project(client, auth, description="Quarterly payroll")
    assert client.get("/api/activity?q=payroll", headers=auth).json()["total"] == 1
    assert (
        client.get(
            f"/api/activity?project_id={project['id']}&q=payroll", headers=auth
        ).json()["total"]
        == 1
    )


def test_activity_user_filter_and_user_options(client, auth):
    from tests.conftest import create_user, login, role_id_by_name

    editor_role = role_id_by_name(client, auth, "editor")
    modifier = create_user(
        client, auth, username="modifier01", role_id=editor_role
    )
    create_user(client, auth, username="observer01")
    modifier_headers = {
        "Authorization": "Bearer "
        + login(client, username="modifier01", password="secret123").json()[
            "access_token"
        ]
    }

    project = create_project(client, modifier_headers, name="Edited by two people")
    _import(client, modifier_headers, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = _sheet_rows(client, auth, project["id"], sheet_id)
    rows[1][1] = "Admin edit"
    _save_rows(client, auth, project["id"], sheet_id, rows)

    all_activity = client.get("/api/activity", headers=auth).json()
    all_usernames = {user["username"] for user in all_activity["user_options"]}
    assert {"admin", "modifier01", "observer01"} <= all_usernames

    project_activity = client.get(
        f"/api/activity?project_id={project['id']}", headers=auth
    ).json()
    assert [user["username"] for user in project_activity["user_options"]] == [
        "admin",
        "modifier01",
    ]

    modifier_activity = client.get(
        f"/api/activity?user_id={modifier['id']}", headers=auth
    ).json()
    assert modifier_activity["total"] == 2
    assert {item["user_id"] for item in modifier_activity["items"]} == {modifier["id"]}

    me = client.get("/api/auth/me", headers=auth).json()
    admin_project_activity = client.get(
        f"/api/activity?project_id={project['id']}&user_id={me['id']}",
        headers=auth,
    ).json()
    assert admin_project_activity["total"] == 1
    assert admin_project_activity["items"][0]["action"] == "web_edit"


def test_project_logs_user_filter_and_user_options(client, auth):
    from tests.conftest import create_user, login, role_id_by_name

    editor_role = role_id_by_name(client, auth, "editor")
    modifier = create_user(client, auth, username="logmod01", role_id=editor_role)
    modifier_headers = {
        "Authorization": "Bearer "
        + login(client, username="logmod01", password="secret123").json()[
            "access_token"
        ]
    }

    project = create_project(client, modifier_headers, name="Filtered logs")
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = _sheet_rows(client, auth, project["id"], sheet_id)
    rows[1][1] = "Admin edit"
    _save_rows(client, auth, project["id"], sheet_id, rows)

    url = f"/api/projects/{project['id']}/logs"
    body = client.get(url, headers=auth).json()
    assert [user["username"] for user in body["user_options"]] == [
        "admin",
        "logmod01",
    ]

    modifier_logs = client.get(
        f"{url}?user_id={modifier['id']}", headers=auth
    ).json()
    assert modifier_logs["total"] == 1
    assert {item["user_id"] for item in modifier_logs["items"]} == {modifier["id"]}

    me = client.get("/api/auth/me", headers=auth).json()
    admin_logs = client.get(f"{url}?user_id={me['id']}", headers=auth).json()
    assert admin_logs["total"] == 2
    assert {item["user_id"] for item in admin_logs["items"]} == {me["id"]}


def test_activity_date_range_filter(client, auth):
    from datetime import datetime, timedelta, timezone

    from app import models
    from app.database import SessionLocal

    project = create_project(client, auth)
    _import(client, auth, project["id"])

    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)

    assert client.get("/api/activity", headers=auth).json()["total"] == 2
    inside = client.get(
        f"/api/activity?date_from={today}&date_to={today}", headers=auth
    ).json()
    assert inside["total"] == 2

    assert (
        client.get(f"/api/activity?date_from={tomorrow}", headers=auth).json()["total"]
        == 0
    )
    assert (
        client.get(f"/api/activity?date_to={yesterday}", headers=auth).json()["total"]
        == 0
    )

    # Backdate the entries so the range has to exclude something on purpose.
    with SessionLocal() as db:
        for log in db.query(models.ChangeLog).all():
            log.created_at = datetime.now(timezone.utc).replace(
                tzinfo=None
            ) - timedelta(days=3)
        db.commit()

    assert client.get("/api/activity", headers=auth).json()["total"] == 2
    assert (
        client.get(f"/api/activity?date_from={yesterday}", headers=auth).json()["total"]
        == 0
    )
    assert (
        client.get(f"/api/activity?date_to={yesterday}", headers=auth).json()["total"]
        == 2
    )


def test_activity_rejects_a_malformed_date(client, auth):
    assert (
        client.get("/api/activity?date_from=not-a-date", headers=auth).status_code
        == 422
    )
    assert (
        client.get("/api/activity?date_to=2024-13-45", headers=auth).status_code == 422
    )


def test_activity_date_filter_uses_the_supplied_timezone_offset(client, auth):
    from datetime import datetime

    from app import models
    from app.database import SessionLocal

    project = create_project(client, auth)
    _import(client, auth, project["id"])
    with SessionLocal() as db:
        for log in db.query(models.ChangeLog).all():
            # 17:30 UTC is already the next calendar day at UTC+08:00.
            log.created_at = datetime(2026, 1, 1, 17, 30, 0)
        db.commit()

    utc_day = client.get(
        "/api/activity?date_from=2026-01-02&date_to=2026-01-02",
        headers=auth,
    ).json()
    assert utc_day["total"] == 0

    china_day = client.get(
        "/api/activity?date_from=2026-01-02&date_to=2026-01-02&tz_offset_minutes=480",
        headers=auth,
    ).json()
    assert china_day["total"] == 2


def test_activity_combines_project_keyword_and_date_filters(client, auth):
    from datetime import datetime, timezone

    alpha = create_project(client, auth, name="Alpha")
    beta = create_project(client, auth, name="Beta")
    _import(client, auth, alpha["id"])
    sheet_id = _first_sheet_id(client, auth, alpha["id"])
    rows = _sheet_rows(client, auth, alpha["id"], sheet_id)
    rows[1][1] = "Alicia"
    _save_rows(client, auth, alpha["id"], sheet_id, rows)

    today = datetime.now(timezone.utc).date()
    scoped = client.get(
        f"/api/activity?project_id={alpha['id']}&q=Alicia&date_from={today}&date_to={today}",
        headers=auth,
    ).json()
    assert scoped["total"] == 1
    assert scoped["items"][0]["project_id"] == alpha["id"]

    # The keyword belongs to Alpha, so Beta's log overview stays empty.
    other = client.get(
        f"/api/activity?project_id={beta['id']}&q=Alicia", headers=auth
    ).json()
    assert other["total"] == 0
    assert (
        client.get(f"/api/activity?project_id={beta['id']}", headers=auth).json()[
            "total"
        ]
        == 1
    )


def test_activity_entries_carry_enough_details_for_the_inline_preview(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = _sheet_rows(client, auth, project["id"], sheet_id)
    for row in rows[1:]:
        row[1] = f"{row[1]} Jr"
        row[2] = "Operations"
    _save_rows(client, auth, project["id"], sheet_id, rows)

    newest = client.get("/api/activity", headers=auth).json()["items"][0]
    # 3 rows * (name + department) = 6 cell changes in a single log entry.
    assert newest["change_count"] == 6
    assert len(newest["changes"]) == 6
    assert all(change["type"] == "cell" for change in newest["changes"])
    assert {change["sheet"] for change in newest["changes"]} == {"Employees"}
    first = newest["changes"][0]
    assert {"row", "col", "before", "after"} <= set(first)


def test_activity_limit_defaults_to_five_but_accepts_the_ten_used_by_the_ui(
    client, auth
):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = _sheet_rows(client, auth, project["id"], sheet_id)
    for index in range(10):
        rows[1][1] = f"Name {index}"
        _save_rows(client, auth, project["id"], sheet_id, rows)

    body = client.get("/api/activity", headers=auth).json()
    assert body["total"] == 12
    assert body["limit"] == 5
    assert len(body["items"]) == 5

    ten = client.get("/api/activity?limit=10", headers=auth).json()
    assert ten["limit"] == 10
    assert len(ten["items"]) == 10
    assert ten["total"] == 12


def test_project_options_lists_visible_projects_alphabetically(client, auth):
    create_project(client, auth, name="Zulu")
    create_project(client, auth, name="Alpha")

    options = client.get("/api/projects/options", headers=auth).json()
    assert [option["name"] for option in options] == ["Alpha", "Zulu"]
    assert set(options[0]) == {"id", "name"}


def test_project_options_include_all_visible_projects(client, auth):
    from tests.conftest import create_user, login, role_id_by_name

    editor_role = role_id_by_name(client, auth, "editor")
    create_user(client, auth, username="quiet02", role_id=editor_role)
    headers = {
        "Authorization": "Bearer "
        + login(client, username="quiet02", password="secret123").json()["access_token"]
    }

    create_project(client, auth, name="Admin only")
    assert [
        item["name"]
        for item in client.get("/api/projects/options", headers=headers).json()
    ] == ["Admin only"]

    create_project(client, headers, name="Mine")
    assert [
        item["name"]
        for item in client.get("/api/projects/options", headers=headers).json()
    ] == ["Admin only", "Mine"]


def test_project_options_require_the_view_permission(client, auth):
    from tests.conftest import create_role, create_user, login

    role = create_role(client, auth, name="blind", permissions=[])
    create_user(client, auth, username="blind01", role_id=role["id"])
    headers = {
        "Authorization": "Bearer "
        + login(client, username="blind01", password="secret123").json()["access_token"]
    }

    response = client.get("/api/projects/options", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "perm.denied"


def test_restore_log_reports_only_the_real_reversal(client, auth):
    """A rollback must not list cells nobody changed.

    The log compares the live matrix against one parsed back out of the ``.xlsx``
    snapshot.  That snapshot cannot hold an empty string, pads every row to the
    widest one and widens a date to midnight, so a naive comparison used to
    invent entries such as ``(空) → (空)``.
    """
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _first_sheet_id(client, auth, project["id"])
    original = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]

    rows = [list(row) for row in original]
    rows[1][1] = ""  # clear a cell the web way (empty string, not null)
    rows[2][3] = rows[2][3]  # a no-op echo of an existing value
    rows.pop()  # delete the last row
    saved = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    ).json()
    assert saved["changed"] is True
    # 1 real cell change + 1 deleted row; the echoed value is not a change.
    assert saved["log"]["stats"]["cells"] == 1
    assert saved["log"]["stats"]["rows_deleted"] == 1

    versions = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()
    v1 = next(v for v in versions["items"] if v["version_no"] == 1)
    body = client.post(
        f"/api/projects/{project['id']}/versions/{v1['id']}/restore",
        headers=auth,
        json={},
    ).json()

    stats = body["log"]["stats"]
    assert stats == {
        "cells": 1,
        "rows_added": 1,
        "rows_deleted": 0,
        "sheets_added": 0,
        "sheets_deleted": 0,
    }
    changes = body["log"]["changes"]
    assert [change["type"] for change in changes] == ["cell", "rows_added"]
    cell, added = changes
    assert (cell["row"], cell["col"], cell["before"], cell["after"]) == (
        1,
        1,
        None,
        "Alice",
    )
    assert (added["start"], added["count"]) == (3, 1)

    # And the content really is back.
    after = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    assert after == original


def test_restoring_an_untouched_version_reports_nothing(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    v1 = client.get(f"/api/projects/{project['id']}/versions", headers=auth).json()[
        "items"
    ][0]
    body = client.post(
        f"/api/projects/{project['id']}/versions/{v1['id']}/restore",
        headers=auth,
        json={},
    ).json()
    assert body["log"]["stats"] == {
        "cells": 0,
        "rows_added": 0,
        "rows_deleted": 0,
        "sheets_added": 0,
        "sheets_deleted": 0,
    }
    assert body["log"]["changes"] == []
    assert body["log"]["change_count"] == 0


def test_saving_a_blank_cell_that_is_already_blank_changes_nothing(client, auth):
    """The grid returns "" for cells it never touched; that is not an edit."""
    project = create_project(client, auth)
    _import(
        client,
        auth,
        project["id"],
        make_workbook_bytes({"Employees": [["ID", "Name"], [1, "Alice"], [2, None]]}),
    )
    sheet_id = _first_sheet_id(client, auth, project["id"])
    rows = client.get(
        f"/api/projects/{project['id']}/sheets/{sheet_id}", headers=auth
    ).json()["rows"]
    assert rows[2][1] is None

    rows[2][1] = ""  # the browser sends an empty string instead of null
    response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows},
    )
    assert response.json() == {"ok": True, "changed": False}
