"""Cell value codec, matrix normalisation, coercion and diffing.

Value representation
--------------------
Cells are stored as JSON primitives (``str`` / ``int`` / ``float`` / ``bool`` /
``None``) so the payload stays compact and directly editable in the browser.
Date-like values keep Excel fidelity through a tiny tagged object::

    {"$type": "date", "value": "2024-05-01"}
    {"$type": "datetime", "value": "2024-05-01T09:30:00"}
    {"$type": "time", "value": "09:30:00"}
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from . import config

TYPE_TAG = "$type"
VALUE_TAG = "value"
_TEMPORAL_TYPES = ("date", "datetime", "time")


# ---------------------------------------------------------------------------
# Encoding / decoding
# ---------------------------------------------------------------------------
def to_jsonable(value: Any) -> Any:
    """Convert an openpyxl cell value into a JSON friendly representation."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        # NaN / inf are not valid JSON.
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return {TYPE_TAG: "datetime", VALUE_TAG: value.isoformat()}
    if isinstance(value, date):
        return {TYPE_TAG: "date", VALUE_TAG: value.isoformat()}
    if isinstance(value, time):
        return {TYPE_TAG: "time", VALUE_TAG: value.isoformat()}
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def from_jsonable(value: Any) -> Any:
    """Convert a stored value back into something openpyxl can write."""
    if isinstance(value, dict) and TYPE_TAG in value:
        kind = value.get(TYPE_TAG)
        raw = value.get(VALUE_TAG)
        try:
            if kind == "datetime":
                return datetime.fromisoformat(str(raw))
            if kind == "date":
                return date.fromisoformat(str(raw))
            if kind == "time":
                return time.fromisoformat(str(raw))
        except (TypeError, ValueError):
            return raw
    return value


def is_blank(value: Any) -> bool:
    if value is None:
        return True
    return isinstance(value, str) and value.strip() == ""


def display_text(value: Any) -> str:
    """Human readable rendering (used for log messages)."""
    if value is None:
        return ""
    if isinstance(value, dict) and TYPE_TAG in value:
        return str(value.get(VALUE_TAG, ""))
    return str(value)


# ---------------------------------------------------------------------------
# Matrix normalisation
# ---------------------------------------------------------------------------
def normalise_matrix(rows: Any, *, trim: bool = True) -> list[list[Any]]:
    """Validate / clean a raw matrix coming from JSON or openpyxl.

    ``trim`` removes trailing blank rows and columns, which is what a freshly
    parsed worksheet needs.  Web edits keep the matrix verbatim so that a user
    deleting the last row really deletes it.
    """
    if not isinstance(rows, list):
        return []
    matrix: list[list[Any]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)):
            continue
        matrix.append([_unify_blank(cell) for cell in row])
        if len(matrix) >= config.MAX_SHEET_ROWS:
            break

    if not trim:
        return matrix
    return trim_matrix(matrix)


def _unify_blank(cell: Any) -> Any:
    """Store an empty cell as ``None``, whatever notation it arrived in.

    Excel cannot tell an empty string from a missing cell, the browser treats
    both as blank, and an ``.xlsx`` round trip turns ``""`` into ``None``.
    Collapsing them at ingestion keeps a single representation in the database,
    which is what makes the change log trustworthy: otherwise clearing an
    already blank cell -- or merely writing a snapshot -- would look like an
    edit (``(blank) -> (blank)``).
    """
    if isinstance(cell, str) and cell == "":
        return None
    return cell if _is_cell(cell) else to_jsonable(cell)


def trim_matrix(rows: list[list[Any]]) -> list[list[Any]]:
    """Drop trailing blank rows and blank columns from *rows*."""
    if not isinstance(rows, list):
        return []
    end = len(rows)
    while end and all(is_blank(cell) for cell in rows[end - 1]):
        end -= 1
    if not end:
        return []

    last_col = 0
    for row in rows[:end]:
        for index, cell in enumerate(row):
            if not is_blank(cell):
                last_col = max(last_col, index + 1)
    if not last_col:
        return []
    return [list(row[:last_col]) for row in rows[:end]]


def _is_cell(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int, float)):
        return True
    if isinstance(value, dict):
        return TYPE_TAG in value
    return False


def matrix_dimensions(rows: list[list[Any]]) -> tuple[int, int]:
    return len(rows), max((len(r) for r in rows), default=0)


# ---------------------------------------------------------------------------
# Value coercion (typing help for the web editor)
# ---------------------------------------------------------------------------
def _parse_temporal(kind: str, text: str) -> str | None:
    try:
        if kind == "date":
            return date.fromisoformat(text).isoformat()
        if kind == "datetime":
            return datetime.fromisoformat(text).isoformat()
        return time.fromisoformat(text).isoformat()
    except ValueError:
        return None


def coerce_value(reference: Any, new: Any) -> Any:
    """Keep the reference cell *type* when the browser sends a plain string.

    HTML inputs always produce strings; without this helper, editing a numeric
    cell would silently turn ``20`` into ``"20"`` (and produce a bogus diff).
    When *reference* is an untyped/blank cell the new value is kept verbatim.
    """
    if not isinstance(new, str):
        return new

    if isinstance(reference, dict):
        kind = reference.get(TYPE_TAG)
        if kind in _TEMPORAL_TYPES:
            parsed = _parse_temporal(kind, new.strip())
            if parsed is not None:
                return {TYPE_TAG: kind, VALUE_TAG: parsed}
        return new

    if isinstance(reference, bool):
        lowered = new.strip().lower()
        if lowered in ("true", "yes", "y", "1"):
            return True
        if lowered in ("false", "no", "n", "0"):
            return False
        return new

    if isinstance(reference, (int, float)):
        text = new.strip()
        if text == "":
            return None
        try:
            number = float(text)
        except ValueError:
            return new
        if isinstance(reference, int) and float(number).is_integer():
            return int(number)
        return number

    return new


def _column_prototypes(
    rows: list[list[Any]], has_header: bool = True
) -> dict[int, Any]:
    """First non-blank value per column, taken from the data rows.

    Used to type new rows that have no counterpart in the previous revision.
    """
    prototypes: dict[int, Any] = {}
    for row in rows[1:] if has_header else rows:
        for index, cell in enumerate(row):
            if index in prototypes or is_blank(cell):
                continue
            prototypes[index] = cell
    return prototypes


def coerce_matrix(
    old_rows: list[list[Any]],
    new_rows: list[list[Any]],
    opcodes: list[tuple[str, int, int, int, int]] | None = None,
    *,
    has_header: bool = True,
) -> list[list[Any]]:
    """Return a copy of *new_rows* with browser strings typed like the originals."""
    if not old_rows or not new_rows:
        return new_rows

    result = [list(row) for row in new_rows]
    prototypes = _column_prototypes(old_rows, has_header)
    plan = opcodes if opcodes is not None else compute_opcodes(old_rows, new_rows)

    for tag, i1, i2, j1, j2 in plan:
        if tag in ("equal", "delete"):
            continue
        for offset in range(j2 - j1):
            new_index = j1 + offset
            if has_header and new_index == 0:
                continue
            old_index = i1 + offset
            old_row = (
                old_rows[old_index] if tag == "replace" and old_index < i2 else None
            )
            row = result[new_index]
            for col in range(len(row)):
                if not isinstance(row[col], str):
                    continue
                reference = (
                    old_row[col] if old_row is not None and col < len(old_row) else None
                )
                if is_blank(reference):
                    reference = prototypes.get(col)
                if reference is not None:
                    row[col] = coerce_value(reference, row[col])
    return result


# ---------------------------------------------------------------------------
# Diffing
# ---------------------------------------------------------------------------
def comparable(value: Any) -> Any:
    """Snapshot-safe form of a cell, used for change detection.

    ``.xlsx`` cannot represent every nuance of the stored JSON: an empty string
    and a missing cell are both blank, ``20.0`` is written and read back as
    ``20``, and a date-only cell comes back as a midnight ``datetime``.  Raw
    comparison would therefore report edits that a snapshot round trip silently
    introduced -- a restore would claim to have changed cells nobody touched.
    Comparing this symmetric form cancels those artefacts out, while the detail
    entries keep reporting the original values.
    """
    if value is None or value == "":
        return None
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, dict) and TYPE_TAG in value:
        kind = str(value.get(TYPE_TAG, ""))
        raw = str(value.get(VALUE_TAG, ""))
        if kind in ("date", "datetime"):
            day, _, clock = raw.partition("T")
            if kind == "date" or clock in ("", "00:00", "00:00:00"):
                return (TYPE_TAG, "datetime", f"{day[:10]}T00:00:00")
        return (TYPE_TAG, kind, raw)
    return value


def _hashable(value: Any) -> Any:
    value = comparable(value)
    if isinstance(value, dict):
        return tuple(sorted((str(k), str(v)) for k, v in value.items()))
    return value


def _row_keys(rows: list[list[Any]]) -> list[tuple[Any, ...]]:
    return [tuple(_hashable(c) for c in row) for row in rows]


def _indexwise_opcodes(
    old_len: int, new_len: int
) -> list[tuple[str, int, int, int, int]]:
    """Cheap fallback for very large sheets: compare row by row."""
    common = min(old_len, new_len)
    opcodes: list[tuple[str, int, int, int, int]] = []
    if common:
        opcodes.append(("replace", 0, common, 0, common))
    if new_len > common:
        opcodes.append(("insert", common, common, common, new_len))
    if old_len > common:
        opcodes.append(("delete", common, old_len, common, common))
    return opcodes


def compute_opcodes(
    old_rows: list[list[Any]], new_rows: list[list[Any]]
) -> list[tuple[str, int, int, int, int]]:
    """Align two matrices.

    ``SequenceMatcher`` is used for realistic sheet sizes so that inserting a
    row is reported as a row insertion instead of "every cell below changed".
    """
    if (
        len(old_rows) <= config.DIFF_SMART_LIMIT
        and len(new_rows) <= config.DIFF_SMART_LIMIT
    ):
        matcher = SequenceMatcher(
            None, _row_keys(old_rows), _row_keys(new_rows), autojunk=False
        )
        return matcher.get_opcodes()
    return _indexwise_opcodes(len(old_rows), len(new_rows))


def diff_rows(
    old_rows: list[list[Any]],
    new_rows: list[list[Any]],
    sheet_name: str,
    *,
    max_details: int | None = None,
    opcodes: list[tuple[str, int, int, int, int]] | None = None,
) -> tuple[dict[str, int], list[dict[str, Any]], bool]:
    """Compare two matrices.

    Returns ``(stats, details, truncated)`` where *details* is capped at
    ``max_details`` entries and *truncated* tells whether more changes existed.
    """
    limit = config.MAX_LOG_DETAILS if max_details is None else max_details
    stats = {"cells": 0, "rows_added": 0, "rows_deleted": 0}
    details: list[dict[str, Any]] = []
    truncated = False

    def add_detail(detail: dict[str, Any]) -> None:
        nonlocal truncated
        if len(details) < limit:
            details.append(detail)
        else:
            truncated = True

    if old_rows == new_rows:
        return stats, details, truncated

    plan = opcodes if opcodes is not None else compute_opcodes(old_rows, new_rows)

    for tag, i1, i2, j1, j2 in plan:
        if tag == "equal":
            continue
        if tag == "insert":
            stats["rows_added"] += j2 - j1
            add_detail(
                {
                    "type": "rows_added",
                    "sheet": sheet_name,
                    "start": j1,
                    "count": j2 - j1,
                }
            )
        elif tag == "delete":
            stats["rows_deleted"] += i2 - i1
            add_detail(
                {
                    "type": "rows_deleted",
                    "sheet": sheet_name,
                    "start": i1,
                    "count": i2 - i1,
                }
            )
        else:  # replace -> go down to cell level
            overlap = min(i2 - i1, j2 - j1)
            for offset in range(overlap):
                old_index = i1 + offset
                new_index = j1 + offset
                old_row = old_rows[old_index]
                new_row = new_rows[new_index]
                width = max(len(old_row), len(new_row))
                for col in range(width):
                    before = old_row[col] if col < len(old_row) else None
                    after = new_row[col] if col < len(new_row) else None
                    if comparable(before) != comparable(after):
                        stats["cells"] += 1
                        add_detail(
                            {
                                "type": "cell",
                                "sheet": sheet_name,
                                "row": new_index,
                                "col": col,
                                "before": before,
                                "after": after,
                            }
                        )
            # A length mismatch inside a replace block is a row addition or
            # removal -- report it as such instead of "N new cells".
            if j2 - j1 > i2 - i1:
                extra = (j2 - j1) - (i2 - i1)
                stats["rows_added"] += extra
                add_detail(
                    {
                        "type": "rows_added",
                        "sheet": sheet_name,
                        "start": j1 + overlap,
                        "count": extra,
                    }
                )
            elif i2 - i1 > j2 - j1:
                extra = (i2 - i1) - (j2 - j1)
                stats["rows_deleted"] += extra
                add_detail(
                    {
                        "type": "rows_deleted",
                        "sheet": sheet_name,
                        "start": i1 + overlap,
                        "count": extra,
                    }
                )
    return stats, details, truncated


def merge_stats(target: dict[str, int], source: dict[str, int]) -> None:
    for key, value in source.items():
        target[key] = target.get(key, 0) + value
