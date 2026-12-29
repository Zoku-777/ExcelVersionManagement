"""Shared pytest fixtures.

The application reads its configuration (and therefore decides where the SQLite
database lives) at *import* time, so the environment has to be prepared before
``app.*`` is imported for the first time.  Everything below therefore runs at
conftest import time, before any test module pulls in the application.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

# --- Environment preparation (must precede `import app.*`) -----------------
_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="evm-tests-"))
os.environ["EVM_DATA_DIR"] = str(_TEST_DATA_DIR)
os.environ["EVM_SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["EVM_ADMIN_USERNAME"] = "admin"
os.environ["EVM_ADMIN_PASSWORD"] = "admin123"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from app import config, models  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_database  # noqa: E402
from app.serializers import role_to_dict  # noqa: E402

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin123"


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    """Remove the temporary data directory once the run is over."""
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean_database():
    """Give every test an empty database seeded with the default accounts."""
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
    shutil.rmtree(config.PROJECT_FILES_DIR, ignore_errors=True)
    config.ensure_dirs()
    with SessionLocal() as db:
        seed_database(db)
    yield


@pytest.fixture()
def client():
    """A ``TestClient`` with the application lifespan executed."""
    with TestClient(app) as test_client:
        yield test_client


def login(
    client: TestClient, username: str = ADMIN_USERNAME, password: str = ADMIN_PASSWORD
):
    """Log in and return the raw response."""
    return client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )


@pytest.fixture()
def admin_token(client) -> str:
    response = login(client)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture()
def auth(admin_token) -> dict:
    """Authorization header for the built-in administrator."""
    return {"Authorization": f"Bearer {admin_token}"}


# ---------------------------------------------------------------------------
# Workbook helpers
# ---------------------------------------------------------------------------
def make_workbook_bytes(sheets: dict[str, list[list]]) -> bytes:
    """Build an in-memory ``.xlsx`` file from ``{sheet_name: rows}``."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        worksheet = workbook.create_sheet(title=name)
        for row in rows:
            worksheet.append(row)
    from io import BytesIO

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


SAMPLE_ROWS = [
    ["ID", "Name", "Department", "Salary", "Hired"],
    [1, "Alice", "Engineering", 12000.5, "2021-03-01"],
    [2, "Bob", "Sales", 9000, "2022-07-15"],
    [3, "Carol", "Marketing", 10500, "2020-01-20"],
]


@pytest.fixture()
def sample_xlsx() -> bytes:
    return make_workbook_bytes({"Employees": SAMPLE_ROWS})


def upload_workbook(
    client, headers, project_id, data: bytes, filename="sample.xlsx", note=""
):
    return client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={
            "file": (
                filename,
                data,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        data={"note": note, "replace": "true"},
    )


def create_project(client, headers, name="Test project", description="") -> dict:
    response = client.post(
        "/api/projects",
        headers=headers,
        json={"name": name, "description": description},
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_user(
    client,
    headers,
    username="tester",
    password="secret123",
    role_id=None,
    display_name="",
) -> dict:
    body = {"username": username, "password": password, "display_name": display_name}
    if role_id is not None:
        body["role_id"] = role_id
    response = client.post("/api/users", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def role_id_by_name(client, headers, name: str) -> int:
    roles = client.get("/api/roles", headers=headers).json()
    items = roles["items"] if isinstance(roles, dict) else roles
    for role in items:
        if role["name"] == name:
            return role["id"]
    raise AssertionError(f"role {name!r} not found")


def create_role(client, headers, name, permissions) -> dict:
    """Insert a legacy-style custom role directly for permission-engine tests."""
    with SessionLocal() as db:
        role = models.Role(name=name, description="", is_system=False)
        role.permissions = list(permissions)
        db.add(role)
        db.commit()
        db.refresh(role)
        data = role_to_dict(role)
        data["user_count"] = 0
        return data
