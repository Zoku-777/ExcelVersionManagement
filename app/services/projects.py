"""High level project operations (create, upload, edit, restore, export)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from .. import config, models
from ..deps import api_error
from ..excel_io import ParsedSheet, build_xlsx, parse_xlsx
from ..matrix import (
    coerce_matrix,
    compute_opcodes,
    diff_rows,
    merge_stats,
    normalise_matrix,
    trim_matrix,
)
from . import versioning


# ---------------------------------------------------------------------------
# Diff helpers
# ---------------------------------------------------------------------------
def _blank_stats() -> dict[str, int]:
    return {
        "cells": 0,
        "rows_added": 0,
        "rows_deleted": 0,
        "sheets_added": 0,
        "sheets_deleted": 0,
    }


def total_changes(stats: dict[str, int]) -> int:
    return sum(int(v) for v in stats.values())


def diff_workbooks(
    old_sheets: list[dict[str, Any]],
    new_sheets: list[dict[str, Any]],
    *,
    max_details: int | None = None,
) -> tuple[dict[str, int], list[dict[str, Any]], bool]:
    """Compare two whole workbooks, matching worksheets by name.

    One side is usually a matrix parsed back out of an ``.xlsx`` snapshot, which
    can never carry trailing blank rows/columns (imports drop them).  Both sides
    are therefore trimmed first, so a stored sheet that simply has blank padding
    at the bottom does not look like a change.
    """
    limit = config.MAX_LOG_DETAILS if max_details is None else max_details
    old_map = {str(s.get("name")): trim_matrix(s.get("rows") or []) for s in old_sheets}
    new_map = {str(s.get("name")): trim_matrix(s.get("rows") or []) for s in new_sheets}

    stats = _blank_stats()
    details: list[dict[str, Any]] = []
    truncated = False

    def push(detail: dict[str, Any]) -> None:
        nonlocal truncated
        if len(details) < limit:
            details.append(detail)
        else:
            truncated = True

    for name, new_rows in new_map.items():
        sheet_stats, sheet_details, sheet_truncated = diff_rows(
            old_map.get(name, []), new_rows, name, max_details=limit - len(details)
        )
        merge_stats(stats, sheet_stats)
        details.extend(sheet_details)
        truncated = truncated or sheet_truncated
        if name not in old_map:
            stats["sheets_added"] += 1
            push({"type": "sheet_added", "sheet": name, "rows": len(new_rows)})

    for name in old_map:
        if name not in new_map:
            stats["sheets_deleted"] += 1
            push({"type": "sheet_deleted", "sheet": name})

    return stats, details, truncated


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def create_project(
    db: Session,
    owner: models.User,
    name: str,
    description: str = "",
) -> models.Project:
    project = models.Project(
        name=name.strip()[:200], description=description or "", owner_id=owner.id
    )
    db.add(project)
    db.flush()
    return project


def initial_upload(
    db: Session,
    project: models.Project,
    user: models.User,
    filename: str,
    content: bytes,
    note: str = "",
) -> tuple[models.ProjectVersion, models.ChangeLog]:
    """Seed an empty project with the contents of *content*."""
    parsed = parse_xlsx(content)
    payload = [
        {"name": sheet.name, "position": sheet.position, "rows": sheet.rows}
        for sheet in parsed
    ]
    versioning.replace_sheets(db, project, payload)
    sheets = versioning.sheets_payload(db, project)

    stats = _blank_stats()
    stats["sheets_added"] = len(sheets)
    stats["rows_added"] = sum(max(len(s["rows"]) - 1, 0) for s in sheets)
    changes = [
        {"type": "sheet_added", "sheet": s["name"], "rows": len(s["rows"])}
        for s in sheets
    ][: config.MAX_LOG_DETAILS]

    version = versioning.record_version(
        db,
        project,
        source="upload",
        action="initial_upload",
        user=user,
        sheets=sheets,
        note=note,
        change_count=total_changes(stats),
        original_filename=filename,
    )
    log = versioning.record_log(
        db,
        project,
        user=user,
        source="upload",
        action="initial_upload",
        note=note,
        stats=stats,
        changes=changes,
        change_count=total_changes(stats),
        version=version,
    )
    return version, log


def upload_replacement(
    db: Session,
    project: models.Project,
    user: models.User,
    filename: str,
    content: bytes,
    note: str = "",
) -> tuple[models.ProjectVersion, models.ChangeLog]:
    """Replace the whole workbook with an uploaded file."""
    parsed = parse_xlsx(content)
    new_payload = [
        {"name": sheet.name, "position": sheet.position, "rows": sheet.rows}
        for sheet in parsed
    ]
    old_payload = versioning.sheets_payload(db, project)

    stats, changes, truncated = diff_workbooks(old_payload, new_payload)
    if truncated:
        changes = changes + [{"type": "truncated"}]

    versioning.replace_sheets(db, project, new_payload)
    sheets = versioning.sheets_payload(db, project)

    version = versioning.record_version(
        db,
        project,
        source="upload",
        action="file_upload",
        user=user,
        sheets=sheets,
        note=note,
        change_count=total_changes(stats),
        original_filename=filename,
    )
    log = versioning.record_log(
        db,
        project,
        user=user,
        source="upload",
        action="file_upload",
        note=note,
        stats=stats,
        changes=changes,
        change_count=total_changes(stats),
        version=version,
    )
    return version, log


# ---------------------------------------------------------------------------
# Web editing
# ---------------------------------------------------------------------------
@dataclass
class SaveResult:
    changed: bool
    version: models.ProjectVersion | None = None
    log: models.ChangeLog | None = None
    stats: dict[str, int] = field(default_factory=_blank_stats)


def claim_sheet_revision(
    db: Session, sheet: models.Sheet, base_revision: str | None
) -> None:
    """Atomically reserve *sheet* for saving when the client supplied a revision.

    The conditional UPDATE acts as a compare-and-swap: only one concurrent
    request can move the row away from the revision it read. Older API clients
    that omit ``base_revision`` keep their previous behaviour.
    """
    if base_revision is None:
        return
    try:
        expected = datetime.fromisoformat(base_revision)
    except (TypeError, ValueError):
        raise api_error(409, "sheet.edit_conflict") from None
    if expected.tzinfo is not None:
        expected = expected.astimezone(timezone.utc).replace(tzinfo=None)

    now = models.utcnow()
    claimed = db.execute(
        update(models.Sheet)
        .where(models.Sheet.id == sheet.id, models.Sheet.updated_at == expected)
        .values(updated_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        raise api_error(409, "sheet.edit_conflict")
    sheet.updated_at = now


def save_sheet_rows(
    db: Session,
    project: models.Project,
    sheet: models.Sheet,
    rows: list[list[Any]],
    user: models.User,
    note: str = "",
) -> SaveResult:
    """Persist a new body for one worksheet and log the resulting diff."""
    raw_rows = normalise_matrix(rows, trim=False)
    old_rows = sheet.rows

    # The browser can only send strings, so re-apply the original cell types
    # before comparing -- otherwise every edited number would look like a
    # number -> text change.
    opcodes = compute_opcodes(old_rows, raw_rows)
    new_rows = coerce_matrix(old_rows, raw_rows, opcodes)

    stats, changes, truncated = diff_rows(
        old_rows, new_rows, sheet.name, opcodes=opcodes
    )
    old_width = max((len(row) for row in old_rows), default=0)
    new_width = max((len(row) for row in new_rows), default=0)
    # Adding/removing only blank columns has no cell-value delta, but it is
    # still a real sheet change that must be persisted and versioned.
    if old_width != new_width and not any(stats.values()):
        stats["columns_changed"] = 1
        changes.append(
            {"type": "columns_changed", "before": old_width, "after": new_width}
        )
    if truncated:
        changes = changes + [{"type": "truncated"}]
    if not any(stats.values()):
        return SaveResult(changed=False)

    sheet.rows = new_rows
    db.flush()
    versioning.sync_counters(db, project)

    version = versioning.record_version(
        db,
        project,
        source="web",
        action="web_edit",
        user=user,
        note=note,
        change_count=total_changes(stats),
    )
    log = versioning.record_log(
        db,
        project,
        user=user,
        source="web",
        action="web_edit",
        note=note,
        stats=stats,
        changes=changes,
        change_count=total_changes(stats),
        version=version,
    )
    return SaveResult(True, version, log, stats)


@dataclass
class SheetCreateResult:
    sheet: models.Sheet
    version: models.ProjectVersion
    log: models.ChangeLog


def add_sheet(
    db: Session,
    project: models.Project,
    user: models.User,
    name: str,
) -> SheetCreateResult:
    name = (name or "").strip()[:128] or "Sheet"
    exists = (
        db.query(models.Sheet)
        .filter(models.Sheet.project_id == project.id, models.Sheet.name == name)
        .first()
    )
    if exists:
        raise api_error(409, "sheet.name_taken")

    position = (
        db.query(models.Sheet).filter(models.Sheet.project_id == project.id).count()
    )
    sheet = models.Sheet(project_id=project.id, name=name, position=position)
    sheet.rows = [["Column 1"]]
    db.add(sheet)
    db.flush()
    versioning.sync_counters(db, project)

    stats = _blank_stats()
    stats["sheets_added"] = 1
    version = versioning.record_version(
        db,
        project,
        source="web",
        action="sheet_created",
        user=user,
        note=f"Add sheet {name}",
        change_count=1,
    )
    log = versioning.record_log(
        db,
        project,
        user=user,
        source="web",
        action="sheet_created",
        note="",
        stats=stats,
        changes=[{"type": "sheet_added", "sheet": name, "rows": 1}],
        change_count=1,
        version=version,
    )
    return SheetCreateResult(sheet=sheet, version=version, log=log)


def delete_sheet(
    db: Session,
    project: models.Project,
    sheet: models.Sheet,
    user: models.User,
) -> None:
    remaining = (
        db.query(models.Sheet)
        .filter(models.Sheet.project_id == project.id, models.Sheet.id != sheet.id)
        .count()
    )
    if remaining == 0:
        raise api_error(400, "sheet.last_sheet")

    name = sheet.name
    db.delete(sheet)
    db.flush()
    versioning.sync_counters(db, project)

    stats = _blank_stats()
    stats["sheets_deleted"] = 1
    version = versioning.record_version(
        db,
        project,
        source="web",
        action="sheet_deleted",
        user=user,
        note=f"Delete sheet {name}",
    )
    versioning.record_log(
        db,
        project,
        user=user,
        source="web",
        action="sheet_deleted",
        note="",
        stats=stats,
        changes=[{"type": "sheet_deleted", "sheet": name}],
        change_count=1,
        version=version,
    )


def rename_sheet(
    db: Session,
    project: models.Project,
    sheet: models.Sheet,
    user: models.User,
    name: str,
) -> models.Sheet:
    new_name = (name or "").strip()[:128]
    if not new_name or new_name == sheet.name:
        return sheet
    exists = (
        db.query(models.Sheet)
        .filter(
            models.Sheet.project_id == project.id,
            models.Sheet.name == new_name,
            models.Sheet.id != sheet.id,
        )
        .first()
    )
    if exists:
        raise api_error(409, "sheet.name_taken")

    old_name = sheet.name
    sheet.name = new_name
    db.flush()

    stats = {"cells": 0, "rows_added": 0, "rows_deleted": 0, "sheets_renamed": 1}
    version = versioning.record_version(
        db,
        project,
        source="web",
        action="sheet_renamed",
        user=user,
        note=f"{old_name} -> {new_name}",
    )
    versioning.record_log(
        db,
        project,
        user=user,
        source="web",
        action="sheet_renamed",
        note="",
        stats=stats,
        changes=[{"type": "sheet_renamed", "sheet": old_name, "new_name": new_name}],
        change_count=1,
        version=version,
    )
    return sheet


# ---------------------------------------------------------------------------
# Single worksheet import
# ---------------------------------------------------------------------------
@dataclass
class SheetImportResult:
    """Outcome of pulling one worksheet out of an uploaded workbook."""

    sheet: models.Sheet
    changed: bool
    version: models.ProjectVersion | None = None
    log: models.ChangeLog | None = None
    stats: dict[str, int] = field(default_factory=_blank_stats)


def _first_sheet_of(content: bytes) -> ParsedSheet:
    """Only ever the first worksheet of an upload, by design."""
    return parse_xlsx(content)[0]


def _record_sheet_import(
    db: Session,
    project: models.Project,
    user: models.User,
    *,
    filename: str,
    note: str,
    stats: dict[str, int],
    changes: list[dict[str, Any]],
) -> tuple[models.ProjectVersion, models.ChangeLog]:
    count = total_changes(stats)
    version = versioning.record_version(
        db,
        project,
        source="upload",
        action="sheet_imported",
        user=user,
        note=note,
        change_count=count,
        original_filename=filename,
    )
    log = versioning.record_log(
        db,
        project,
        user=user,
        source="upload",
        action="sheet_imported",
        note=note,
        stats=stats,
        changes=changes,
        change_count=count,
        version=version,
    )
    return version, log


def import_sheet_replacement(
    db: Session,
    project: models.Project,
    sheet: models.Sheet,
    user: models.User,
    filename: str,
    content: bytes,
    note: str = "",
) -> SheetImportResult:
    """Overwrite one worksheet with the first worksheet of *content*.

    The sheet keeps its name and position; only its matrix is swapped.
    """
    source = _first_sheet_of(content)
    # Both sides are trimmed before comparing: a web edit can leave blank
    # padding behind, while a parsed workbook never carries any, and the
    # difference would otherwise be logged as a change.
    old_rows = trim_matrix(sheet.rows)
    new_rows = trim_matrix(source.rows)

    opcodes = compute_opcodes(old_rows, new_rows)
    stats, changes, truncated = diff_rows(
        old_rows, new_rows, sheet.name, opcodes=opcodes
    )
    if truncated:
        changes = changes + [{"type": "truncated"}]
    if not any(stats.values()):
        return SheetImportResult(sheet, changed=False)

    sheet.rows = new_rows
    db.flush()
    versioning.sync_counters(db, project)
    version, log = _record_sheet_import(
        db, project, user, filename=filename, note=note, stats=stats, changes=changes
    )
    return SheetImportResult(sheet, changed=True, version=version, log=log, stats=stats)


def import_sheet_as_new(
    db: Session,
    project: models.Project,
    user: models.User,
    filename: str,
    content: bytes,
    name: str = "",
    note: str = "",
) -> SheetImportResult:
    """Add the first worksheet of *content* to *project* as a new worksheet."""
    source = _first_sheet_of(content)
    sheet_name = (name or source.name or "Sheet").strip()[:128] or "Sheet"
    taken = (
        db.query(models.Sheet)
        .filter(models.Sheet.project_id == project.id, models.Sheet.name == sheet_name)
        .first()
    )
    if taken:
        raise api_error(409, "sheet.name_taken")

    position = (
        db.query(models.Sheet).filter(models.Sheet.project_id == project.id).count()
    )
    sheet = models.Sheet(project_id=project.id, name=sheet_name, position=position)
    sheet.rows = source.rows
    db.add(sheet)
    db.flush()
    versioning.sync_counters(db, project)

    stats = _blank_stats()
    stats["sheets_added"] = 1
    stats["rows_added"] = max(len(source.rows) - 1, 0)
    changes = [{"type": "sheet_added", "sheet": sheet_name, "rows": len(source.rows)}]
    version, log = _record_sheet_import(
        db, project, user, filename=filename, note=note, stats=stats, changes=changes
    )
    return SheetImportResult(sheet, changed=True, version=version, log=log, stats=stats)


# ---------------------------------------------------------------------------
# Restore & export
# ---------------------------------------------------------------------------
def restore_version(
    db: Session,
    project: models.Project,
    version: models.ProjectVersion,
    user: models.User,
    note: str = "",
) -> tuple[models.ProjectVersion, models.ChangeLog]:
    path = Path(version.file_path)
    if not path.exists():
        raise api_error(410, "version.snapshot_missing")

    # An empty comment falls back to the language-neutral ``vN`` marker that the
    # front end renders as "restored from v0001".
    comment = (note or "").strip() or versioning.version_label(version.version_no)

    parsed = parse_xlsx(path)
    new_payload = [
        {"name": sheet.name, "position": sheet.position, "rows": sheet.rows}
        for sheet in parsed
    ]
    old_payload = versioning.sheets_payload(db, project)
    stats, changes, truncated = diff_workbooks(old_payload, new_payload)
    if truncated:
        changes = changes + [{"type": "truncated"}]

    versioning.replace_sheets(db, project, new_payload)
    sheets = versioning.sheets_payload(db, project)

    new_version = versioning.record_version(
        db,
        project,
        source="restore",
        action="version_restore",
        user=user,
        sheets=sheets,
        note=comment,
        change_count=total_changes(stats),
        original_filename=version.original_filename,
    )
    log = versioning.record_log(
        db,
        project,
        user=user,
        source="restore",
        action="version_restore",
        note=comment,
        stats=stats,
        changes=changes,
        change_count=total_changes(stats),
        version=new_version,
    )
    return new_version, log


def export_bytes(db: Session, project: models.Project) -> bytes:
    sheets = versioning.sheets_payload(db, project)
    if not sheets:
        sheets = [{"name": "Sheet1", "position": 0, "rows": []}]
    return build_xlsx(sheets)


def export_sheet_bytes(sheet: models.Sheet) -> bytes:
    """Serialise a single worksheet as a one-sheet workbook."""
    return build_xlsx([{"name": sheet.name, "position": 0, "rows": sheet.rows}])


def delete_project(db: Session, project: models.Project) -> None:
    project_id = project.id
    db.delete(project)
    db.flush()
    versioning.remove_project_files(project_id)


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------
def project_to_dict(
    project: models.Project, *, latest_version: int | None = None
) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "status": project.status,
        "owner_id": project.owner_id,
        "owner_name": (
            project.owner.display_name or project.owner.username
            if project.owner
            else None
        ),
        "owner_username": project.owner.username if project.owner else None,
        "current_version_no": project.current_version_no,
        "current_version_label": versioning.version_label(project.current_version_no),
        "sheet_count": project.sheet_count,
        "row_count": project.row_count,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


def log_to_dict(log: models.ChangeLog) -> dict[str, Any]:
    return {
        "id": log.id,
        "project_id": log.project_id,
        "version_id": log.version_id,
        "user_id": log.user_id,
        "user_name": (log.user.display_name or log.user.username) if log.user else None,
        "username": log.user.username if log.user else None,
        "source": log.source,
        "action": log.action,
        # The user's own comment for the version this entry produced.
        "note": log.note,
        # Only the version row stores the uploaded file name, and it is the
        # useful detail for the log list now that ``note`` is a free comment.
        "original_filename": (
            log.version.original_filename if log.version is not None else None
        ),
        "stats": log.stats,
        "changes": log.changes,
        "change_count": log.change_count,
        "created_at": log.created_at,
    }


def version_to_dict(version: models.ProjectVersion) -> dict[str, Any]:
    return {
        "id": version.id,
        "version_no": version.version_no,
        "label": versioning.version_label(version.version_no),
        "source": version.source,
        "action": version.action,
        "note": version.note,
        "created_by": version.created_by,
        "user_name": (
            (version.creator.display_name or version.creator.username)
            if version.creator
            else None
        ),
        "username": version.creator.username if version.creator else None,
        "created_at": version.created_at,
        "file_size": version.file_size,
        "original_filename": version.original_filename,
        "sheet_count": version.sheet_count,
        "row_count": version.row_count,
        "change_count": version.change_count,
    }
