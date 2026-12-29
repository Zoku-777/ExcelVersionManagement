"""Project, worksheet, version and activity endpoints."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import config, models, permissions, schemas
from ..database import get_db
from ..deps import (
    api_error,
    can_edit_project,
    ensure_project_writable,
    get_current_user,
    get_project_for_user,
    project_flags,
    require_permission,
)
from ..excel_io import ExcelError, ExcelTooManyRowsError
from ..services import projects as project_service
from ..services import versioning

router = APIRouter(prefix="/api", tags=["projects"])

ALLOWED_SUFFIXES = (".xlsx", ".xlsm")
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
async def _read_upload(file: UploadFile | None) -> tuple[str, bytes]:
    if file is None or not file.filename:
        raise api_error(400, "file.missing")
    name = Path(file.filename).name
    if not name.lower().endswith(ALLOWED_SUFFIXES):
        raise api_error(400, "file.invalid_format", suffixes=".xlsx, .xlsm")
    data = await file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise api_error(413, "file.too_large", mb=config.MAX_UPLOAD_MB)
    if not data:
        raise api_error(400, "file.empty")
    return name, data


def _attachment(filename: str, data: bytes) -> Response:
    ascii_name = filename.encode("ascii", "ignore").decode("ascii") or "download.xlsx"
    disposition = (
        f'attachment; filename="{ascii_name}"; ' f"filename*=UTF-8''{quote(filename)}"
    )
    return Response(
        content=data,
        media_type=XLSX_MIME,
        headers={"Content-Disposition": disposition},
    )


def _visible_project_query(
    db: Session,
    user: models.User,
    q: str | None = None,
    owner_id: int | None = None,
    status: str | None = None,
):
    """Projects *user* may read.

    ``project.edit_all`` and ``project.delete_all`` both imply
    ``project.view_all``, so the single scope code below is the whole story.
    """
    query = db.query(models.Project)
    if not user.has(permissions.PROJECT_VIEW_ALL):
        query = query.filter(models.Project.owner_id == user.id)
    if owner_id is not None:
        query = query.filter(models.Project.owner_id == owner_id)
    if status:
        query = query.filter(models.Project.status == status)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            models.Project.name.ilike(pattern)
            | models.Project.description.ilike(pattern)
        )
    return query


def _latest_log_map(db: Session, project_ids: list[int]) -> dict[int, dict]:
    if not project_ids:
        return {}
    newest = (
        db.query(
            models.ChangeLog.project_id.label("project_id"),
            func.max(models.ChangeLog.id).label("log_id"),
        )
        .filter(models.ChangeLog.project_id.in_(project_ids))
        .group_by(models.ChangeLog.project_id)
        .subquery()
    )
    logs = (
        db.query(models.ChangeLog)
        .join(newest, models.ChangeLog.id == newest.c.log_id)
        .all()
    )
    return {log.project_id: project_service.log_to_dict(log) for log in logs}


def _activity_counts(db: Session, project_ids: list[int]) -> dict[int, int]:
    if not project_ids:
        return {}
    rows = (
        db.query(models.ChangeLog.project_id, func.count(models.ChangeLog.id))
        .filter(models.ChangeLog.project_id.in_(project_ids))
        .group_by(models.ChangeLog.project_id)
        .all()
    )
    return {project_id: count for project_id, count in rows}


def _keyword_clause(column, keyword: str):
    """Case-insensitive ``LIKE %keyword%`` with the wildcards escaped."""
    escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


def _log_filters(
    project_ids: list[int],
    *,
    q: str | None = None,
    comment: str | None = None,
    user_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    tz_offset_minutes: int = 0,
) -> list:
    """WHERE clauses shared by the change-log overview query and its count.

    ``changes_json`` stores the cell-level before/after payload, so the ``q``
    keyword matches the modified *content* and the log metadata.  ``comment``
    narrows the search to the author's comment for the version, which is what
    the "comment" filter box on the log page uses.
    Dates are interpreted as local calendar days at ``tz_offset_minutes``
    east of UTC, then converted to the naive UTC values stored in SQLite.
    """
    filters = [models.ChangeLog.project_id.in_(project_ids or [-1])]
    if user_id is not None:
        filters.append(models.ChangeLog.user_id == user_id)
    offset = timedelta(minutes=tz_offset_minutes)
    if date_from is not None:
        filters.append(
            models.ChangeLog.created_at
            >= datetime.combine(date_from, time.min) - offset
        )
    if date_to is not None:
        filters.append(
            models.ChangeLog.created_at
            <= datetime.combine(date_to, time.max) - offset
        )
    keyword = (q or "").strip()
    if keyword:
        filters.append(
            _keyword_clause(models.ChangeLog.changes_json, keyword)
            | _keyword_clause(models.ChangeLog.note, keyword)
        )
    comment_keyword = (comment or "").strip()
    if comment_keyword:
        filters.append(_keyword_clause(models.ChangeLog.note, comment_keyword))
    return filters


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------
@router.get("/projects")
def list_projects(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    q: str | None = Query(None, max_length=200),
    owner_id: int | None = Query(None),
    status: str | None = Query(None, pattern=r"^(active|archived)$"),
    user: models.User = Depends(require_permission(permissions.PROJECT_VIEW)),
    db: Session = Depends(get_db),
) -> dict:
    query = _visible_project_query(db, user, q, owner_id, status)
    total = query.count()
    items = (
        query.order_by(models.Project.updated_at.desc(), models.Project.id.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )

    ids = [p.id for p in items]
    latest = _latest_log_map(db, ids)
    counts = _activity_counts(db, ids)

    payload = []
    for project in items:
        data = project_service.project_to_dict(project)
        data.update(project_flags(user, project))
        data["latest_log"] = latest.get(project.id)
        data["log_count"] = counts.get(project.id, 0)
        payload.append(data)

    return {"total": total, "page": page, "size": size, "items": payload}


@router.get("/projects/options")
def project_options(
    user: models.User = Depends(require_permission(permissions.PROJECT_VIEW)),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Lightweight project list used by the change-log filter dropdown.

    Declared before ``/projects/{project_id}`` so the literal path wins.
    """
    rows = (
        _visible_project_query(db, user)
        .with_entities(models.Project.id, models.Project.name)
        .order_by(models.Project.name.asc(), models.Project.id.asc())
        .all()
    )
    return [{"id": project_id, "name": name} for project_id, name in rows]


@router.post("/projects", status_code=201)
def create_project(
    payload: schemas.ProjectCreate,
    user: models.User = Depends(require_permission(permissions.PROJECT_EDIT)),
    db: Session = Depends(get_db),
) -> dict:
    project = project_service.create_project(
        db, user, payload.name, payload.description
    )
    versioning.record_log(
        db,
        project,
        user=user,
        source="system",
        action="project_created",
        note=(payload.note or payload.description or ""),
        stats={},
        changes=[],
        change_count=0,
    )
    db.commit()
    db.refresh(project)
    data = project_service.project_to_dict(project)
    data.update(project_flags(user, project))
    return data


@router.get("/projects/{project_id}")
def get_project(
    project_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user)
    data = project_service.project_to_dict(project)
    data.update(project_flags(user, project))
    data["sheets"] = versioning.sheet_metadata(db, project)
    data["log_count"] = versioning.count_logs(db, project.id)
    data["upload_count"] = versioning.count_logs(db, project.id, source="upload")

    versions = (
        db.query(models.ProjectVersion)
        .filter(models.ProjectVersion.project_id == project.id)
        .order_by(models.ProjectVersion.version_no.desc())
        .limit(20)
        .all()
    )
    data["versions"] = [project_service.version_to_dict(v) for v in versions]
    data["logs"] = [
        project_service.log_to_dict(log)
        for log in versioning.recent_logs(db, project_id=project.id, limit=5)
    ]
    return data


@router.patch("/projects/{project_id}")
def update_project(
    project_id: int,
    payload: schemas.ProjectUpdate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    if payload.name is not None:
        project.name = payload.name.strip()[:200]
    if payload.description is not None:
        project.description = payload.description
    if payload.status is not None:
        project.status = payload.status
    db.commit()
    db.refresh(project)
    data = project_service.project_to_dict(project)
    data.update(project_flags(user, project))
    return data


@router.delete("/projects/{project_id}")
def delete_project(
    project_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="delete")
    project_service.delete_project(db, project)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Activity overview
# ---------------------------------------------------------------------------
def _activity_user_options(db: Session, project_id: int | None) -> list[dict]:
    """Known users for the log filter, narrowed to actual editors for one project."""
    query = db.query(
        models.User.id, models.User.username, models.User.display_name
    )
    if project_id is not None:
        query = (
            query.join(
                models.ChangeLog, models.ChangeLog.user_id == models.User.id
            )
            .filter(models.ChangeLog.project_id == project_id)
            .distinct()
        )
    rows = query.order_by(models.User.username.asc(), models.User.id.asc()).all()
    return [
        {"id": user_id, "username": username, "display_name": display_name}
        for user_id, username, display_name in rows
    ]


@router.get("/activity")
def activity(
    limit: int = Query(5, ge=1, le=50),
    project_id: int | None = Query(None),
    q: str | None = Query(None, max_length=200),
    comment: str | None = Query(None, max_length=200),
    user_id: int | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    tz_offset_minutes: int = Query(0, ge=-840, le=840),
    user: models.User = Depends(require_permission(permissions.PROJECT_VIEW)),
    db: Session = Depends(get_db),
) -> dict:
    if project_id is not None:
        project = get_project_for_user(project_id, db, user)
        ids = [project.id]
    else:
        ids = [
            row.id
            for row in _visible_project_query(db, user)
            .with_entities(models.Project.id)
            .all()
        ]

    filters = _log_filters(
        ids,
        q=q,
        comment=comment,
        user_id=user_id,
        date_from=date_from,
        date_to=date_to,
        tz_offset_minutes=tz_offset_minutes,
    )
    total = db.query(func.count(models.ChangeLog.id)).filter(*filters).scalar() or 0
    logs = (
        db.query(models.ChangeLog)
        .filter(*filters)
        .order_by(models.ChangeLog.created_at.desc(), models.ChangeLog.id.desc())
        .limit(limit)
        .all()
    )
    project_names = {
        p.id: p.name
        for p in db.query(models.Project.id, models.Project.name)
        .filter(models.Project.id.in_(ids or [-1]))
        .all()
    }
    items = []
    for log in logs:
        data = project_service.log_to_dict(log)
        data["project_name"] = project_names.get(log.project_id)
        items.append(data)
    return {
        "total": total,
        "limit": limit,
        "items": items,
        "user_options": _activity_user_options(db, project_id),
    }


@router.get("/projects/{project_id}/logs")
def project_logs(
    project_id: int,
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=200),
    comment: str | None = Query(None, max_length=200),
    user_id: int | None = Query(None),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user)
    filters = _log_filters([project.id], q=q, comment=comment, user_id=user_id)
    total = db.query(func.count(models.ChangeLog.id)).filter(*filters).scalar() or 0
    logs = (
        db.query(models.ChangeLog)
        .filter(*filters)
        .order_by(models.ChangeLog.created_at.desc(), models.ChangeLog.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "items": [project_service.log_to_dict(log) for log in logs],
        "user_options": _activity_user_options(db, project.id),
    }


# ---------------------------------------------------------------------------
# Upload / export
# ---------------------------------------------------------------------------
@router.post("/projects/{project_id}/upload")
async def upload_workbook(
    project_id: int,
    file: UploadFile = File(...),
    note: str = Form("", max_length=1000),
    replace: bool = Form(True),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    ensure_project_writable(project)
    filename, data = await _read_upload(file)

    try:
        if project.sheet_count == 0 or project.current_version_no == 0:
            version, log = project_service.initial_upload(
                db, project, user, filename, data, note
            )
            created = True
        elif replace:
            version, log = project_service.upload_replacement(
                db, project, user, filename, data, note
            )
            created = False
        else:
            raise api_error(409, "project.already_initialised")
    except ExcelTooManyRowsError as exc:
        db.rollback()
        raise api_error(
            413,
            "sheet.too_many_rows",
            max_rows=exc.max_rows,
            sheet=exc.sheet_name,
        ) from exc
    except ExcelError as exc:
        db.rollback()
        raise api_error(400, "file.parse_failed", reason=str(exc)) from exc

    db.commit()
    db.refresh(project)
    return {
        "ok": True,
        "created": created,
        "version": project_service.version_to_dict(version),
        "log": project_service.log_to_dict(log),
        "project": project_service.project_to_dict(project),
    }


@router.get("/projects/{project_id}/export")
def export_workbook(
    project_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project_for_user(project_id, db, user)
    data = project_service.export_bytes(db, project)
    label = versioning.version_label(project.current_version_no)
    return _attachment(f"{project.name}_{label}.xlsx", data)


@router.get("/projects/{project_id}/versions")
def list_versions(
    project_id: int,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user)
    query = db.query(models.ProjectVersion).filter(
        models.ProjectVersion.project_id == project.id
    )
    total = query.count()
    versions = (
        query.order_by(models.ProjectVersion.version_no.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "items": [project_service.version_to_dict(v) for v in versions],
    }


@router.get("/projects/{project_id}/versions/{version_id}/download")
def download_version(
    project_id: int,
    version_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project_for_user(project_id, db, user)
    version = db.get(models.ProjectVersion, version_id)
    if version is None or version.project_id != project.id:
        raise api_error(404, "version.not_found")
    path = Path(version.file_path)
    if not path.exists():
        raise api_error(410, "version.snapshot_missing")
    label = versioning.version_label(version.version_no)
    return _attachment(f"{project.name}_{label}.xlsx", path.read_bytes())


@router.post("/projects/{project_id}/versions/{version_id}/restore")
def restore_version(
    project_id: int,
    version_id: int,
    payload: schemas.RestoreRequest | None = None,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    ensure_project_writable(project)
    version = db.get(models.ProjectVersion, version_id)
    if version is None or version.project_id != project.id:
        raise api_error(404, "version.not_found")
    note = payload.note if payload else ""
    try:
        new_version, log = project_service.restore_version(
            db, project, version, user, note
        )
    except ExcelTooManyRowsError as exc:
        db.rollback()
        raise api_error(
            413,
            "sheet.too_many_rows",
            max_rows=exc.max_rows,
            sheet=exc.sheet_name,
        ) from exc
    except ExcelError as exc:
        db.rollback()
        raise api_error(400, "file.parse_failed", reason=str(exc)) from exc
    db.commit()
    db.refresh(project)
    return {
        "ok": True,
        "version": project_service.version_to_dict(new_version),
        "log": project_service.log_to_dict(log),
        "project": project_service.project_to_dict(project),
    }


# ---------------------------------------------------------------------------
# Worksheets
# ---------------------------------------------------------------------------
@router.get("/projects/{project_id}/sheets")
def list_sheets(
    project_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    project = get_project_for_user(project_id, db, user)
    return versioning.sheet_metadata(db, project)


@router.post("/projects/{project_id}/sheets", status_code=201)
def create_sheet(
    project_id: int,
    payload: schemas.SheetCreate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    ensure_project_writable(project)
    result = project_service.add_sheet(db, project, user, payload.name)
    db.commit()
    db.refresh(project)
    db.refresh(result.sheet)
    return {
        "id": result.sheet.id,
        "name": result.sheet.name,
        "position": result.sheet.position,
        "row_count": result.sheet.row_count,
        "col_count": result.sheet.col_count,
        "version": project_service.version_to_dict(result.version),
        "log": project_service.log_to_dict(result.log),
    }


@router.get("/projects/{project_id}/sheets/{sheet_id}")
def get_sheet(
    project_id: int,
    sheet_id: int,
    offset: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=100000),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user)
    sheet = _sheet_or_404(db, project, sheet_id)
    rows = sheet.rows
    total = len(rows)
    if limit is not None:
        rows = rows[offset : offset + limit]
    return {
        "id": sheet.id,
        "name": sheet.name,
        "position": sheet.position,
        "total_rows": total,
        "col_count": sheet.col_count,
        "offset": offset if limit is not None else 0,
        "rows": rows,
        "revision": versioning.sheet_revision(sheet),
        "can_edit": can_edit_project(user, project),
        "can_write": project_flags(user, project)["can_write"],
    }


@router.put("/projects/{project_id}/sheets/{sheet_id}")
def save_sheet(
    project_id: int,
    sheet_id: int,
    payload: schemas.SheetSaveRequest,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    sheet = _sheet_or_404(db, project, sheet_id)

    if len(payload.rows) > config.MAX_SHEET_ROWS:
        raise api_error(413, "sheet.too_many_rows", max_rows=config.MAX_SHEET_ROWS)

    ensure_project_writable(project)
    project_service.claim_sheet_revision(db, sheet, payload.base_revision)
    result = project_service.save_sheet_rows(
        db, project, sheet, payload.rows, user, payload.note
    )
    if not result.changed:
        db.rollback()
        return {"ok": True, "changed": False}

    db.commit()
    db.refresh(sheet)
    db.refresh(project)
    return {
        "ok": True,
        "changed": True,
        "version": (
            project_service.version_to_dict(result.version) if result.version else None
        ),
        "log": project_service.log_to_dict(result.log) if result.log else None,
        "sheet": {
            "id": sheet.id,
            "name": sheet.name,
            "row_count": sheet.row_count,
            "col_count": sheet.col_count,
        },
    }


@router.patch("/projects/{project_id}/sheets/{sheet_id}")
def rename_sheet(
    project_id: int,
    sheet_id: int,
    payload: schemas.SheetRename,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    ensure_project_writable(project)
    sheet = _sheet_or_404(db, project, sheet_id)
    sheet = project_service.rename_sheet(db, project, sheet, user, payload.name)
    db.commit()
    return {"id": sheet.id, "name": sheet.name}


@router.delete("/projects/{project_id}/sheets/{sheet_id}")
def delete_sheet(
    project_id: int,
    sheet_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project_for_user(project_id, db, user, action="edit")
    ensure_project_writable(project)
    sheet = _sheet_or_404(db, project, sheet_id)
    project_service.delete_sheet(db, project, sheet, user)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Single worksheet import / export
# ---------------------------------------------------------------------------
@router.get("/projects/{project_id}/sheets/{sheet_id}/export")
def export_sheet(
    project_id: int,
    sheet_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Download one worksheet as a workbook holding just that sheet."""
    project = get_project_for_user(project_id, db, user)
    sheet = _sheet_or_404(db, project, sheet_id)
    data = project_service.export_sheet_bytes(sheet)
    label = versioning.version_label(project.current_version_no)
    return _attachment(f"{project.name}_{sheet.name}_{label}.xlsx", data)


@router.post("/projects/{project_id}/sheets/import")
async def import_sheet(
    project_id: int,
    file: UploadFile = File(...),
    mode: str = Form("replace"),
    sheet_id: int | None = Form(None),
    name: str = Form("", max_length=200),
    note: str = Form("", max_length=1000),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Import the *first* worksheet of ``file`` into this project.

    ``mode=replace`` overwrites the worksheet named by ``sheet_id`` while
    keeping its name and position; ``mode=new`` appends the uploaded worksheet
    as an extra sheet (``name`` overrides the one stored in the file).
    """
    if mode not in ("replace", "new"):
        raise api_error(400, "sheet.import_mode_invalid", mode=mode)
    project = get_project_for_user(project_id, db, user, action="edit")
    ensure_project_writable(project)
    filename, data = await _read_upload(file)

    try:
        if mode == "new":
            result = project_service.import_sheet_as_new(
                db, project, user, filename, data, name=name, note=note
            )
        else:
            if sheet_id is None:
                raise api_error(400, "sheet.import_target_missing")
            sheet = _sheet_or_404(db, project, sheet_id)
            result = project_service.import_sheet_replacement(
                db, project, sheet, user, filename, data, note=note
            )
    except ExcelTooManyRowsError as exc:
        db.rollback()
        raise api_error(
            413,
            "sheet.too_many_rows",
            max_rows=exc.max_rows,
            sheet=exc.sheet_name,
        ) from exc
    except ExcelError as exc:
        db.rollback()
        raise api_error(400, "file.parse_failed", reason=str(exc)) from exc

    if not result.changed:
        db.rollback()
        return {"ok": True, "changed": False, "mode": mode}

    db.commit()
    db.refresh(project)
    db.refresh(result.sheet)
    return {
        "ok": True,
        "changed": True,
        "mode": mode,
        "sheet": {
            "id": result.sheet.id,
            "name": result.sheet.name,
            "position": result.sheet.position,
            "row_count": result.sheet.row_count,
            "col_count": result.sheet.col_count,
        },
        "version": project_service.version_to_dict(result.version),
        "log": project_service.log_to_dict(result.log),
        "project": project_service.project_to_dict(project),
    }


def _sheet_or_404(db: Session, project: models.Project, sheet_id: int) -> models.Sheet:
    sheet = db.get(models.Sheet, sheet_id)
    if sheet is None or sheet.project_id != project.id:
        raise api_error(404, "sheet.not_found")
    return sheet
