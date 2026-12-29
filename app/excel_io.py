"""Excel (``.xlsx``) import / export helpers built on ``openpyxl``."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from . import config
from .matrix import from_jsonable, normalise_matrix, to_jsonable

_ILLEGAL_TITLE = re.compile(r"[\\/*?:\[\]]")
MAX_TITLE_LENGTH = 31


class ExcelError(Exception):
    """Raised when a workbook cannot be parsed."""


class ExcelTooManyRowsError(ExcelError):
    """Raised when a worksheet exceeds ``MAX_SHEET_ROWS``."""

    def __init__(self, sheet_name: str, max_rows: int) -> None:
        super().__init__(f"worksheet '{sheet_name}' exceeds {max_rows} rows")
        self.sheet_name = sheet_name
        self.max_rows = max_rows


@dataclass
class ParsedSheet:
    name: str
    position: int
    rows: list[list[Any]] = field(default_factory=list)


def _safe_title(name: str, fallback: str) -> str:
    cleaned = _ILLEGAL_TITLE.sub("_", (name or "").strip()) or fallback
    return cleaned[:MAX_TITLE_LENGTH]


def parse_xlsx(source: bytes | str | Path | io.BufferedIOBase) -> list[ParsedSheet]:
    """Parse a workbook into a list of :class:`ParsedSheet`.

    The first row of every worksheet is treated as the header row; it is kept
    as row ``0`` of the returned matrix so that no information is lost.
    """
    stream = io.BytesIO(source) if isinstance(source, bytes) else source
    try:
        workbook = load_workbook(stream, data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many error types
        raise ExcelError(f"unreadable workbook: {exc}") from exc

    sheets: list[ParsedSheet] = []
    try:
        for index, worksheet in enumerate(workbook.worksheets):
            rows: list[list[Any]] = []
            try:
                for raw_row in worksheet.iter_rows(values_only=True):
                    if len(rows) >= config.MAX_SHEET_ROWS:
                        raise ExcelTooManyRowsError(
                            worksheet.title, config.MAX_SHEET_ROWS
                        )
                    rows.append([to_jsonable(cell) for cell in raw_row])
            except ExcelTooManyRowsError:
                raise
            except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
                raise ExcelError(
                    f"failed to read worksheet '{worksheet.title}': {exc}"
                ) from exc
            sheets.append(
                ParsedSheet(
                    name=worksheet.title,
                    position=index,
                    rows=normalise_matrix(rows),
                )
            )
    finally:
        workbook.close()

    if not sheets:
        raise ExcelError("workbook contains no worksheet")
    return sheets


def build_xlsx(sheets: list[dict[str, Any]]) -> bytes:
    """Serialise sheets (``{"name": ..., "rows": [[...]]}``) to xlsx bytes."""
    workbook = Workbook()
    workbook.remove(workbook.active)

    used: set[str] = set()
    for index, sheet in enumerate(sheets):
        title = _safe_title(str(sheet.get("name") or ""), f"Sheet{index + 1}")
        candidate = title
        suffix = 1
        while candidate.lower() in used:
            suffix += 1
            candidate = f"{title[: MAX_TITLE_LENGTH - 3]}_{suffix}"[:MAX_TITLE_LENGTH]
        used.add(candidate.lower())

        worksheet = workbook.create_sheet(title=candidate)
        for row in sheet.get("rows") or []:
            worksheet.append([from_jsonable(value) for value in row])

    if not workbook.worksheets:
        workbook.create_sheet(title="Sheet1")

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def sheet_summary(sheets: list[dict[str, Any]]) -> tuple[int, int]:
    """Return ``(sheet_count, data_row_count)``.  Header rows are excluded."""
    total = 0
    for sheet in sheets:
        rows = sheet.get("rows") or []
        total += max(len(rows) - 1, 0)
    return len(sheets), total
