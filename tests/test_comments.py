"""Per-version comments: how they are stored, shown and searched.

Every action that writes a version asks the author for a free comment -- the
same role the message of a ``git push`` plays.  The comment is stored twice on
purpose: on the version row (so the version list can show it) and on the change
log entry (so the log can render and search it).
"""

from __future__ import annotations

from tests.conftest import create_project, make_workbook_bytes, upload_workbook

ROWS = [
    ["ID", "Name", "Salary"],
    [1, "Alice", 12000],
    [2, "Bob", 9000],
]


def _import(client, headers, project_id, note=""):
    response = upload_workbook(
        client,
        headers,
        project_id,
        make_workbook_bytes({"Employees": ROWS}),
        note=note,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _sheet_id(client, headers, project_id):
    return client.get(f"/api/projects/{project_id}", headers=headers).json()["sheets"][
        0
    ]["id"]


def _rows(client, headers, project_id, sheet_id):
    return client.get(
        f"/api/projects/{project_id}/sheets/{sheet_id}", headers=headers
    ).json()["rows"]


# ---------------------------------------------------------------------------
# Storing the comment
# ---------------------------------------------------------------------------
def test_upload_comment_lands_on_both_the_version_and_the_log(client, auth):
    project = create_project(client, auth)
    body = _import(client, auth, project["id"], note="Initial HR export")

    assert body["version"]["note"] == "Initial HR export"
    assert body["log"]["note"] == "Initial HR export"


def test_project_creation_accepts_a_comment(client, auth):
    explicit = client.post(
        "/api/projects",
        headers=auth,
        json={"name": "With comment", "description": "", "note": "Kick-off import"},
    ).json()
    logs = client.get(f"/api/projects/{explicit['id']}/logs", headers=auth).json()[
        "items"
    ]
    assert logs[0]["action"] == "project_created"
    assert logs[0]["note"] == "Kick-off import"

    # Without a comment the description keeps being the fallback.
    described = client.post(
        "/api/projects",
        headers=auth,
        json={"name": "No comment", "description": "Quarterly payroll"},
    ).json()
    logs = client.get(f"/api/projects/{described['id']}/logs", headers=auth).json()[
        "items"
    ]
    assert logs[0]["note"] == "Quarterly payroll"


def test_web_edit_comment_lands_on_both_the_version_and_the_log(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    sheet_id = _sheet_id(client, auth, project["id"])
    rows = _rows(client, auth, project["id"], sheet_id)
    rows[1][2] = 13500

    response = client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows, "note": "Raise for Alice"},
    )
    body = response.json()
    assert body["version"]["note"] == "Raise for Alice"
    assert body["log"]["note"] == "Raise for Alice"


def test_sheet_import_comment_reaches_the_log(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])

    response = client.post(
        f"/api/projects/{project['id']}/sheets/import",
        headers=auth,
        files={
            "file": (
                "extra.xlsx",
                make_workbook_bytes({"Employees": ROWS + [[3, "Carol", 10500]]}),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        data={"mode": "new", "name": "Q3 hires", "note": "Added the Q3 hires"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["log"]["note"] == "Added the Q3 hires"
    # The file name is no longer smuggled into the comment; it travels in its
    # own field so the log can still show what was uploaded.
    assert body["log"]["original_filename"] == "extra.xlsx"


def test_comment_is_trimmed_and_may_be_empty(client, auth):
    project = create_project(client, auth)
    body = _import(client, auth, project["id"], note="   padded   ")
    assert body["log"]["note"] == "padded"

    project2 = create_project(client, auth)
    silent = _import(client, auth, project2["id"], note="   ")
    # Whitespace only means "no comment", never a version full of blanks.
    assert silent["log"]["note"] == ""
    assert silent["version"]["note"] == ""


def test_restore_keeps_the_marker_when_the_comment_is_blank(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"])
    version = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()["items"][0]

    response = client.post(
        f"/api/projects/{project['id']}/versions/{version['id']}/restore",
        headers=auth,
        json={"note": "   "},
    )
    assert response.json()["log"]["note"] == "v0001"


# ---------------------------------------------------------------------------
# Showing the comment
# ---------------------------------------------------------------------------
def test_versions_and_logs_endpoints_expose_the_comment(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"], note="Initial HR export")

    versions = client.get(
        f"/api/projects/{project['id']}/versions", headers=auth
    ).json()["items"]
    assert versions[0]["note"] == "Initial HR export"

    logs = client.get(f"/api/projects/{project['id']}/logs", headers=auth).json()
    assert logs["items"][0]["note"] == "Initial HR export"


# ---------------------------------------------------------------------------
# Searching the comment
# ---------------------------------------------------------------------------
def test_activity_can_search_only_the_comment(client, auth):
    project = create_project(client, auth, description="Quarterly payroll")
    _import(client, auth, project["id"], note="payroll figures refreshed")

    # ``q`` searches the comment too, so the keyword hits both the description
    # of the new project (stored as its log note) and the upload comment...
    assert client.get("/api/activity?q=payroll", headers=auth).json()["total"] == 2
    # ...while ``comment`` only ever looks at the comment text.
    only_comment = client.get("/api/activity?comment=refreshed", headers=auth).json()
    assert only_comment["total"] == 1
    assert only_comment["items"][0]["note"] == "payroll figures refreshed"
    # A word that only appears in the *content* of a change is never matched by
    # the comment box.
    assert client.get("/api/activity?comment=Alice", headers=auth).json()["total"] == 0


def test_comment_search_escapes_sql_wildcards(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"], note="100% verified")

    assert client.get("/api/activity?comment=%25", headers=auth).json()["total"] == 1
    assert (
        client.get("/api/activity?comment=under_score", headers=auth).json()["total"]
        == 0
    )


def test_project_logs_support_keyword_and_comment_filters(client, auth):
    project = create_project(client, auth)
    _import(client, auth, project["id"], note="baseline snapshot")
    sheet_id = _sheet_id(client, auth, project["id"])
    rows = _rows(client, auth, project["id"], sheet_id)
    rows[1][1] = "Alicia"
    client.put(
        f"/api/projects/{project['id']}/sheets/{sheet_id}",
        headers=auth,
        json={"rows": rows, "note": "fixed the name"},
    )

    url = f"/api/projects/{project['id']}/logs"

    # No filter: the project itself, the upload and the edit.
    assert client.get(url, headers=auth).json()["total"] == 3
    # Content keyword: "Alice" survives only as the before value of the edit.
    assert client.get(f"{url}?q=Alice", headers=auth).json()["total"] == 1
    # Comment filter: matched against the comment text alone.
    assert client.get(f"{url}?comment=snapshot", headers=auth).json()["total"] == 1
    assert client.get(f"{url}?comment=fixed", headers=auth).json()["total"] == 1
    assert client.get(f"{url}?comment=missing", headers=auth).json()["total"] == 0
    # The two filters combine with AND.
    combined = client.get(f"{url}?q=Alice&comment=snapshot", headers=auth).json()
    assert combined["total"] == 0
    # Paging still works while a filter is active.
    paged = client.get(f"{url}?comment=snapshot&limit=1&offset=0", headers=auth).json()
    assert paged["total"] == 1
    assert len(paged["items"]) == 1
