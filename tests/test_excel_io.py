"""Unit tests for :mod:`app.excel_io`."""

from __future__ import annotations

import io
from datetime import date, datetime, time
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from app import excel_io
from app.excel_io import (
    ExcelError,
    ExcelTooManyRowsError,
    build_xlsx,
    parse_xlsx,
    sheet_summary,
)
from app.matrix import diff_rows, trim_matrix
from tests.conftest import SAMPLE_ROWS

XLSX_MAGIC = b"PK\x03\x04"


def _workbook_bytes(sheets: dict[str, list[list]]) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        worksheet = workbook.create_sheet(title=name)
        for row in rows:
            worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def test_parse_keeps_the_header_row_and_the_sheet_order():
    sheets = parse_xlsx(
        _workbook_bytes({"Zeta": [["a", "b"], [1, 2]], "Alpha": [["x"], [9]]})
    )
    assert [sheet.name for sheet in sheets] == ["Zeta", "Alpha"]
    assert [sheet.position for sheet in sheets] == [0, 1]
    assert sheets[0].rows == [["a", "b"], [1, 2]]


def test_parse_types_cells_and_tags_dates():
    data = _workbook_bytes(
        {
            "S": [
                ["n", "f", "b", "d", "dt", "t", "s"],
                [
                    7,
                    1.5,
                    True,
                    date(2024, 5, 1),
                    datetime(2024, 5, 1, 9, 30, 15),
                    time(9, 30),
                    "hi",
                ],
            ]
        }
    )
    rows = parse_xlsx(data)[0].rows
    assert rows[1][0] == 7
    assert rows[1][1] == 1.5
    assert rows[1][2] is True
    # openpyxl widens a date-only cell to midnight, so it comes back as a
    # datetime; the tag keeps the value lossless either way.
    assert rows[1][3] == {"$type": "datetime", "value": "2024-05-01T00:00:00"}
    assert rows[1][4] == {"$type": "datetime", "value": "2024-05-01T09:30:15"}
    assert rows[1][5] == {"$type": "time", "value": "09:30:00"}
    assert rows[1][6] == "hi"


def test_parse_trims_trailing_blank_rows_and_columns():
    rows = parse_xlsx(_workbook_bytes({"S": [["a", ""], ["", ""], ["", ""]]}))[0].rows
    assert rows == [["a"]]


def test_parse_rejects_unreadable_input():
    with pytest.raises(ExcelError):
        parse_xlsx(b"definitely not a workbook")


def test_parse_rejects_rows_beyond_the_configured_limit(monkeypatch):
    monkeypatch.setattr(excel_io.config, "MAX_SHEET_ROWS", 3)

    exact = _workbook_bytes({"S": [["h"], [1], [2]]})
    assert len(parse_xlsx(exact)[0].rows) == 3

    too_long = _workbook_bytes({"S": [["h"], [1], [2], [3]]})
    with pytest.raises(ExcelTooManyRowsError) as excinfo:
        parse_xlsx(too_long)
    assert excinfo.value.sheet_name == "S"
    assert excinfo.value.max_rows == 3


def test_parse_does_not_silently_keep_a_partial_sheet(monkeypatch):
    class _BrokenWorksheet:
        title = "Broken"

        def iter_rows(self, values_only=True):  # noqa: ARG002
            yield ("header",)
            raise ValueError("corrupt row")

    class _BrokenWorkbook:
        worksheets = [_BrokenWorksheet()]

        def close(self) -> None:  # pragma: no cover - nothing to close
            pass

    monkeypatch.setattr(excel_io, "load_workbook", lambda *a, **k: _BrokenWorkbook())
    with pytest.raises(ExcelError, match="failed to read worksheet 'Broken'"):
        parse_xlsx(b"whatever")


def test_parse_rejects_a_workbook_without_sheets(monkeypatch):
    class _EmptyWorkbook:
        worksheets: list = []

        def close(self) -> None:  # pragma: no cover - nothing to close
            pass

    monkeypatch.setattr(excel_io, "load_workbook", lambda *a, **k: _EmptyWorkbook())
    with pytest.raises(ExcelError):
        parse_xlsx(b"whatever")


def test_parse_accepts_a_path(tmp_path: Path):
    target = tmp_path / "book.xlsx"
    target.write_bytes(_workbook_bytes({"S": [["a"], [1]]}))
    assert parse_xlsx(target)[0].rows == [["a"], [1]]


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------
def test_build_creates_one_worksheet_per_sheet():
    data = build_xlsx(
        [
            {"name": "Employees", "rows": [["ID", "Name"], [1, "Alice"]]},
            {"name": "Notes", "rows": [["text"]]},
        ]
    )
    assert data.startswith(XLSX_MAGIC)

    workbook = load_workbook(io.BytesIO(data))
    assert workbook.sheetnames == ["Employees", "Notes"]
    assert list(workbook["Employees"].values) == [("ID", "Name"), (1, "Alice")]


def test_build_sanitises_illegal_and_duplicate_titles():
    data = build_xlsx(
        [
            {"name": "a/b:c*d?e[f]g", "rows": []},
            {"name": "Same", "rows": []},
            {"name": "same", "rows": []},
        ]
    )
    names = load_workbook(io.BytesIO(data)).sheetnames
    assert names[0] == "a_b_c_d_e_f_g"
    assert names[1] == "Same"
    assert names[2].lower().startswith("same_")


def test_build_truncates_over_long_titles():
    data = build_xlsx([{"name": "x" * 60, "rows": []}])
    assert len(load_workbook(io.BytesIO(data)).sheetnames[0]) == 31


def test_build_falls_back_to_a_default_sheet():
    assert load_workbook(io.BytesIO(build_xlsx([]))).sheetnames == ["Sheet1"]


def test_build_restores_temporal_values():
    data = build_xlsx(
        [
            {
                "name": "S",
                "rows": [
                    ["d", "t"],
                    [
                        {"$type": "date", "value": "2024-05-01"},
                        {"$type": "time", "value": "09:30:00"},
                    ],
                ],
            }
        ]
    )
    worksheet = load_workbook(io.BytesIO(data))["S"]
    assert worksheet.cell(row=2, column=1).value == datetime(2024, 5, 1)
    assert worksheet.cell(row=2, column=2).value == time(9, 30)


# ---------------------------------------------------------------------------
# Round trip
# ---------------------------------------------------------------------------
def test_round_trip_preserves_values_and_sheets():
    sheets = [{"name": "Employees", "rows": SAMPLE_ROWS}]
    re_parsed = parse_xlsx(build_xlsx(sheets))
    assert [sheet.name for sheet in re_parsed] == ["Employees"]
    assert re_parsed[0].rows == SAMPLE_ROWS


def test_sheet_summary_excludes_header_rows():
    assert sheet_summary([]) == (0, 0)
    assert sheet_summary([{"rows": [["h"], [1], [2]]}]) == (1, 2)
    assert sheet_summary([{"rows": []}, {"rows": [["h"]]}]) == (2, 0)


# ---------------------------------------------------------------------------
# Snapshot fidelity
# ---------------------------------------------------------------------------
def test_a_snapshot_round_trip_does_not_look_like_an_edit():
    """The change log compares stored rows against a parsed snapshot.

    The snapshot is lossy on purpose (Excel has no empty string, pads rows to the
    widest one, drops trailing blanks, widens a date to midnight), so the
    comparison has to absorb those artefacts -- otherwise restoring a version
    reports edits nobody made.
    """
    stored = [
        ["id", "a", "b", "c"],
        [1, "", None, "v"],
        [2, 20.0, {"$type": "date", "value": "2024-05-01"}, "x"],
        [3, "d"],  # ragged row, must stay ragged in the database
        [None, None, None, None],  # trailing blank row
    ]
    restored = parse_xlsx(
        build_xlsx([{"name": "S", "position": 0, "rows": stored}])
    )[0].rows

    # The round trip is genuinely lossy -- that is the whole point.
    assert restored != stored

    stats, details, truncated = diff_rows(trim_matrix(stored), restored, "S")
    assert stats == {"cells": 0, "rows_added": 0, "rows_deleted": 0}
    assert details == [] and truncated is False
