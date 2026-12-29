"""Version snapshots and the change-log audit trail."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.orm import Session

from .. import config, models
from ..excel_io import build_xlsx

# ---------------------------------------------------------------------------
# Version labels
# ---------------------------------------------------------------------------
#: Versions are displayed and written to disk as ``v0001`` … ``v9999``: at least
#: four digits, zero padded.  The database keeps the plain integer
#: (``version_no``) so ordering, the ``(project_id, version_no)`` uniqueness
#: constraint and the ``current_version_no`` counter all stay numeric — only
#: labels and file names are padded.  Numbers above 9999 simply grow an extra
#: digit (``v10000``) rather than wrapping.
VERSION_LABEL_WIDTH = 4


def version_label(version_no: int | None) -> str:
    """Return the human-facing label of a version, e.g. ``v0001``."""
    return f"v{int(version_no or 0):0{VERSION_LABEL_WIDTH}d}"


def sheet_revision(sheet: models.Sheet) -> str:
    """Opaque token used by clients to detect concurrent worksheet edits."""
    return sheet.updated_at.isoformat() if sheet.updated_at else ""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def project_dir(project_id: int) -> Path:
    path = config.PROJECT_FILES_DIR / str(project_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def version_file(project_id: int, version_no: int) -> Path:
    """Snapshot path for a version.

    Snapshots written before the label switch are still named ``v00001.xlsx``;
    their exact path is stored on the version row, so they stay downloadable.
    """
    return project_dir(project_id) / f"{version_label(version_no)}.xlsx"


def remove_project_files(project_id: int) -> None:
    path = config.PROJECT_FILES_DIR / str(project_id)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


# ---------------------------------------------------------------------------
# Payload helpers
# ---------------------------------------------------------------------------
def sheets_payload(db: Session, project: models.Project) -> list[dict[str, Any]]:
    """Return the current sheets as ``[{"name", "position", "rows"}]``."""
    sheets = (
        db.query(models.Sheet)
        .filter(models.Sheet.project_id == project.id)
        .order_by(models.Sheet.position, models.Sheet.id)
        .all()
    )
    return [
        {
            "id": sheet.id,
            "name": sheet.name,
            "position": sheet.position,
            "rows": sheet.rows,
        }
        for sheet in sheets
    ]


def sheet_metadata(db: Session, project: models.Project) -> list[dict[str, Any]]:
    """Lightweight sheet list (no row payload) for the project page."""
    sheets = (
        db.query(models.Sheet)
        .filter(models.Sheet.project_id == project.id)
        .order_by(models.Sheet.position, models.Sheet.id)
        .all()
    )
    return [
        {
            "id": sheet.id,
            "name": sheet.name,
            "position": sheet.position,
            "row_count": sheet.row_count,
            "col_count": sheet.col_count,
            "updated_at": sheet.updated_at,
        }
        for sheet in sheets
    ]


def replace_sheets(
    db: Session, project: models.Project, sheets: list[dict[str, Any]]
) -> None:
    """Replace every worksheet of *project* with *sheets*."""
    db.query(models.Sheet).filter(models.Sheet.project_id == project.id).delete(
        synchronize_session=False
    )
    db.flush()
    for item in sheets:
        sheet = models.Sheet(
            project_id=project.id,
            name=str(item.get("name") or "Sheet1")[:128],
            position=int(item.get("position") or 0),
        )
        sheet.rows = item.get("rows") or []
        db.add(sheet)
    db.flush()
    sync_counters(db, project)


def sync_counters(db: Session, project: models.Project) -> None:
    """Refresh the denormalised counters stored on the project row."""
    sheets = db.query(models.Sheet).filter(models.Sheet.project_id == project.id).all()
    project.sheet_count = len(sheets)
    project.row_count = sum(max(sheet.row_count - 1, 0) for sheet in sheets)


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------
def record_version(
    db: Session,
    project: models.Project,
    *,
    source: str,
    action: str,
    user: models.User | None,
    sheets: list[dict[str, Any]] | None = None,
    note: str = "",
    change_count: int = 0,
    original_filename: str | None = None,
) -> models.ProjectVersion:
    """Snapshot the workbook, bump the version counter and persist the row.

    ``note`` holds the author's comment for the new version -- the very field
    the change log stores and the log search reads.
    """
    payload = sheets if sheets is not None else sheets_payload(db, project)

    data = build_xlsx(payload)
    # Allocate the version number atomically in SQLite so two concurrent
    # requests can never receive the same snapshot filename.
    version_no = db.execute(
        update(models.Project)
        .where(models.Project.id == project.id)
        .values(
            current_version_no=models.Project.current_version_no + 1,
            updated_at=models.utcnow(),
        )
        .returning(models.Project.current_version_no)
        .execution_options(synchronize_session=False)
    ).scalar_one()
    project.current_version_no = version_no

    target = version_file(project.id, version_no)
    tmp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(target)
    finally:
        if tmp.exists():
            tmp.unlink()

    version = models.ProjectVersion(
        project_id=project.id,
        version_no=version_no,
        source=source,
        action=action,
        note=(note or "").strip(),
        created_by=user.id if user else None,
        file_path=str(target),
        file_size=len(data),
        original_filename=original_filename,
        sheet_count=len(payload),
        row_count=sum(max(len(item.get("rows") or []) - 1, 0) for item in payload),
        change_count=change_count,
    )
    db.add(version)
    db.flush()
    return version


# ---------------------------------------------------------------------------
# Change log
# ---------------------------------------------------------------------------
def record_log(
    db: Session,
    project: models.Project,
    *,
    user: models.User | None,
    source: str,
    action: str,
    note: str = "",
    stats: dict[str, int] | None = None,
    changes: list[dict[str, Any]] | None = None,
    change_count: int = 0,
    version: models.ProjectVersion | None = None,
) -> models.ChangeLog:
    log = models.ChangeLog(
        project_id=project.id,
        version_id=version.id if version else None,
        user_id=user.id if user else None,
        source=source,
        action=action,
        note=(note or "").strip(),
        change_count=change_count,
    )
    log.stats = stats or {}
    log.changes = changes or []
    db.add(log)
    return log


def recent_logs(
    db: Session,
    project_ids: list[int] | None = None,
    limit: int = 5,
    project_id: int | None = None,
) -> list[models.ChangeLog]:
    query = db.query(models.ChangeLog)
    if project_id is not None:
        query = query.filter(models.ChangeLog.project_id == project_id)
    elif project_ids is not None:
        if not project_ids:
            return []
        query = query.filter(models.ChangeLog.project_id.in_(project_ids))
    return (
        query.order_by(models.ChangeLog.created_at.desc(), models.ChangeLog.id.desc())
        .limit(limit)
        .all()
    )


def count_logs(db: Session, project_id: int, *, source: str | None = None) -> int:
    query = db.query(models.ChangeLog).filter(models.ChangeLog.project_id == project_id)
    if source:
        query = query.filter(models.ChangeLog.source == source)
    return query.count()
