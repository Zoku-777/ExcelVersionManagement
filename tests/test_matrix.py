"""Unit tests for :mod:`app.matrix` (codec, coercion, diffing)."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal

from app import config
from app.matrix import (
    coerce_matrix,
    coerce_value,
    comparable,
    compute_opcodes,
    diff_rows,
    display_text,
    from_jsonable,
    is_blank,
    matrix_dimensions,
    merge_stats,
    normalise_matrix,
    to_jsonable,
)


# ---------------------------------------------------------------------------
# Codec
# ---------------------------------------------------------------------------
def test_scalars_survive_a_round_trip():
    for value in [None, True, False, 0, 42, -7, 3.5, "text", ""]:
        assert to_jsonable(value) == value
        assert from_jsonable(to_jsonable(value)) == value


def test_temporal_values_are_tagged_and_restored():
    date_cell = to_jsonable(date(2024, 5, 1))
    assert date_cell == {"$type": "date", "value": "2024-05-01"}
    assert from_jsonable(date_cell) == date(2024, 5, 1)

    stamp_cell = to_jsonable(datetime(2024, 5, 1, 9, 30, 15))
    assert stamp_cell == {"$type": "datetime", "value": "2024-05-01T09:30:15"}
    assert from_jsonable(stamp_cell) == datetime(2024, 5, 1, 9, 30, 15)

    time_cell = to_jsonable(time(9, 30))
    assert time_cell == {"$type": "time", "value": "09:30:00"}
    assert from_jsonable(time_cell) == time(9, 30)


def test_broken_temporal_payloads_fall_back_to_the_raw_string():
    assert from_jsonable({"$type": "date", "value": "not-a-date"}) == "not-a-date"
    # An unknown tag is passed through untouched.
    marker = {"$type": "mystery", "value": "x"}
    assert from_jsonable(marker) is marker


def test_unsupported_scalar_types_are_stringified():
    assert to_jsonable(Decimal("1.25")) == 1.25
    assert to_jsonable(b"bytes") == "bytes"
    assert to_jsonable(object()) != "" and isinstance(to_jsonable(object()), str)


def test_non_finite_floats_become_blank():
    assert to_jsonable(float("nan")) is None
    assert to_jsonable(float("inf")) is None
    assert to_jsonable(float("-inf")) is None


def test_is_blank_and_display_text():
    assert is_blank(None) is True
    assert is_blank("") is True
    assert is_blank("   ") is True
    assert is_blank("0") is False
    assert is_blank(0) is False

    assert display_text(None) == ""
    assert display_text(12) == "12"
    assert display_text({"$type": "date", "value": "2024-01-02"}) == "2024-01-02"


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def test_normalise_trims_trailing_blanks():
    rows = [["a", "b", ""], [1, 2, ""], ["", "", ""]]
    assert normalise_matrix(rows) == [["a", "b"], [1, 2]]


def test_normalise_keeps_interior_blanks_as_a_single_notation():
    # An empty string and a missing cell are the same thing to Excel and to the
    # browser, so they are stored identically; otherwise a snapshot round trip
    # would turn "" into None and look like an edit.
    rows = [["a", "", "c"], [1, None, 3]]
    assert normalise_matrix(rows) == [["a", None, "c"], [1, None, 3]]


def test_empty_strings_are_stored_as_missing_cells():
    assert normalise_matrix([["a", "", ""]], trim=False) == [["a", None, None]]
    assert normalise_matrix([["", ""]], trim=False) == [[None, None]]
    # Whitespace is a value, not a blank (the web editor can show and keep it).
    assert normalise_matrix([[" "]], trim=False) == [[" "]]


def test_normalise_without_trim_keeps_everything():
    rows = [["a"], ["", ""], ["", ""]]
    assert normalise_matrix(rows, trim=False) == [["a"], [None, None], [None, None]]


def test_normalise_tolerates_junk_and_truncates_ragged_rows():
    assert normalise_matrix("not a matrix") == []
    assert normalise_matrix([1, 2, 3]) == []
    assert normalise_matrix([["a", "b", "c"], ["d"]]) == [["a", "b", "c"], ["d"]]


def test_normalise_of_an_all_blank_sheet_is_empty():
    assert normalise_matrix([["", " "], [None, ""]]) == []


def test_normalise_respects_the_row_cap():
    rows = [[index] for index in range(config.MAX_SHEET_ROWS + 10)]
    assert len(normalise_matrix(rows, trim=False)) == config.MAX_SHEET_ROWS


def test_normalise_converts_raw_python_values():
    rows = [[date(2024, 1, 1), Decimal("2.5"), b"raw"]]
    assert normalise_matrix(rows) == [
        [{"$type": "date", "value": "2024-01-01"}, 2.5, "raw"]
    ]


def test_matrix_dimensions():
    assert matrix_dimensions([]) == (0, 0)
    assert matrix_dimensions([["a", "b", "c"], ["d"]]) == (2, 3)


# ---------------------------------------------------------------------------
# Coercion
# ---------------------------------------------------------------------------
def test_coerce_value_keeps_integers_integral():
    assert coerce_value(20, "20") == 20
    assert isinstance(coerce_value(20, "20"), int)
    # A decimal typed into an int column becomes a float rather than losing data.
    assert coerce_value(20, "20.5") == 20.5
    # Text in a numeric column is kept as typed so the user notices.
    assert coerce_value(20, "twenty") == "twenty"


def test_coerce_value_blanks_a_cleared_numeric_cell():
    assert coerce_value(20, "") is None
    assert coerce_value(20, "   ") is None


def test_coerce_value_handles_floats_and_booleans():
    assert coerce_value(1.5, "2") == 2.0
    assert coerce_value(True, "true") is True
    assert coerce_value(False, "yes") is True
    assert coerce_value(True, "0") is False
    assert coerce_value(True, "maybe") == "maybe"


def test_coerce_value_parses_tagged_temporal_cells():
    assert coerce_value({"$type": "date", "value": "2020-01-01"}, "2024-05-06") == {
        "$type": "date",
        "value": "2024-05-06",
    }
    # Unparseable text is preserved as-is so the user sees the problem.
    assert (
        coerce_value({"$type": "date", "value": "2020-01-01"}, "06/05/2024")
        == "06/05/2024"
    )


def test_coerce_value_passes_through_non_strings_and_blank_references():
    assert coerce_value(None, "anything") == "anything"
    assert coerce_value("header", "value") == "value"
    assert coerce_value(20, 21) == 21
    assert coerce_value(20, None) is None


def test_coerce_matrix_types_new_values_from_the_reference_column():
    old = [["ID", "Name", "Salary"], [1, "Alice", 12000]]
    new = [["ID", "Name", "Salary"], ["1", "Alice", "13000"]]
    coerced = coerce_matrix(old, new)
    assert coerced[1][0] == 1
    assert coerced[1][2] == 13000
    assert isinstance(coerced[1][2], int)


def test_coerce_matrix_never_rewrites_the_header_row():
    old = [["ID", "1"], [1, 2]]
    new = [["ID", "1"]]  # header only
    coerced = coerce_matrix(old, new)
    assert coerced[0] == ["ID", "1"]


def test_coerce_matrix_uses_column_prototypes_for_inserted_rows():
    old = [["Name", "Salary"], ["Alice", 12000], ["Bob", 9000]]
    new = [
        ["Name", "Salary"],
        ["Alice", 12000],
        ["Bob", 9000],
        ["Carol", "7500"],
    ]
    coerced = coerce_matrix(old, new)
    assert coerced[3][1] == 7500
    assert isinstance(coerced[3][1], int)


def test_coerce_matrix_is_a_noop_for_empty_inputs():
    assert coerce_matrix([], [["1"]]) == [["1"]]
    assert coerce_matrix([["1"]], []) == []


# ---------------------------------------------------------------------------
# Diffing
# ---------------------------------------------------------------------------
def test_diff_reports_a_single_cell_change():
    old = [["ID", "Name"], [1, "Alice"]]
    new = [["ID", "Name"], [1, "Alicia"]]
    stats, details, truncated = diff_rows(old, new, "Sheet1")
    assert stats == {"cells": 1, "rows_added": 0, "rows_deleted": 0}
    assert details == [
        {
            "type": "cell",
            "sheet": "Sheet1",
            "row": 1,
            "col": 1,
            "before": "Alice",
            "after": "Alicia",
        }
    ]
    assert truncated is False


def test_diff_of_identical_matrices_is_empty():
    rows = [["a"], [1]]
    assert diff_rows(rows, rows, "S") == (
        {"cells": 0, "rows_added": 0, "rows_deleted": 0},
        [],
        False,
    )


def test_inserted_row_is_reported_as_an_insertion():
    old = [["ID"], [1], [3]]
    new = [["ID"], [1], [2], [3]]
    stats, details, _ = diff_rows(old, new, "S")
    assert stats["rows_added"] == 1
    assert stats["cells"] == 0
    assert details[0]["type"] == "rows_added"


def test_deleted_row_is_reported_as_a_deletion():
    old = [["ID"], [1], [2], [3]]
    new = [["ID"], [1], [3]]
    stats, details, _ = diff_rows(old, new, "S")
    assert stats["rows_deleted"] == 1
    assert details[0]["type"] == "rows_deleted"


def test_replacing_one_row_with_two_counts_cells_and_a_row():
    old = [["ID", "Name"], [1, "Alice"]]
    new = [["ID", "Name"], [1, "Alice"], [2, "Bob"]]
    stats, details, _ = diff_rows(old, new, "S")
    assert stats["rows_added"] == 1
    types = [detail["type"] for detail in details]
    assert "rows_added" in types


def test_shifted_cells_are_reported_as_edits_not_row_changes():
    old = [["ID", "Name"], [1, "Alice"], [2, "Bob"]]
    new = [["ID", "Name"], [1, "Alice"], [2, "Robert"]]
    stats, _, _ = diff_rows(old, new, "S")
    assert stats == {"cells": 1, "rows_added": 0, "rows_deleted": 0}


def test_a_contiguous_block_of_new_rows_is_one_detail():
    """Details stay small: a pasted block is a single ``rows_added`` entry."""
    old = [["x"], [0]]
    new = [["x"], [0], [1], [2], [3], [4], [5]]
    stats, details, truncated = diff_rows(old, new, "S")
    assert stats == {"cells": 0, "rows_added": 5, "rows_deleted": 0}
    added = [detail for detail in details if detail["type"] == "rows_added"]
    assert len(added) == 1
    assert added[0]["count"] == 5
    assert truncated is False


def test_details_are_capped_and_flag_truncation():
    old = [["x"], [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]]
    new = [["x"], list(range(1, 11))]
    stats, details, truncated = diff_rows(old, new, "S", max_details=3)
    assert stats["cells"] == 10
    assert len(details) == 3
    assert truncated is True


def test_diff_uses_configured_detail_cap_by_default():
    width = config.MAX_LOG_DETAILS + 40
    old = [["x"], [0] * width]
    new = [["x"], list(range(1, width + 1))]
    _, details, truncated = diff_rows(old, new, "S")
    assert len(details) == config.MAX_LOG_DETAILS
    assert truncated is True


def test_merge_stats_accumulates_across_sheets():
    total = {"cells": 1, "rows_added": 0, "rows_deleted": 0}
    merge_stats(total, {"cells": 2, "rows_added": 3})
    assert total == {"cells": 3, "rows_added": 3, "rows_deleted": 0}


def test_large_sheets_fall_back_to_indexwise_comparison():
    def fake_matrix(size: int, marker: int) -> list[list[int]]:
        return [[marker * 1_000_000 + index] for index in range(size)]

    old = fake_matrix(config.DIFF_SMART_LIMIT + 1, 1)
    new = fake_matrix(config.DIFF_SMART_LIMIT + 1, 2)
    opcodes = compute_opcodes(old, new)
    assert len(opcodes) == 1 and opcodes[0][0] == "replace"


# ---------------------------------------------------------------------------
# Snapshot fidelity
#
# The change log compares a matrix stored in the database against one parsed
# back out of an .xlsx snapshot.  A snapshot cannot represent every nuance of
# the stored JSON, so the comparison must ignore those differences: otherwise a
# restore reports edits nobody made.
# ---------------------------------------------------------------------------
def test_comparable_cancels_snapshot_artefacts():
    assert comparable("") == comparable(None)
    assert comparable(20.0) == comparable(20)
    assert comparable({"$type": "date", "value": "2024-05-01"}) == comparable(
        {"$type": "datetime", "value": "2024-05-01T00:00:00"}
    )
    assert comparable({"$type": "time", "value": "09:30:00"}) == comparable(
        {"$type": "time", "value": "09:30:00"}
    )


def test_comparable_keeps_real_differences():
    # Whitespace is visible in the web editor, so it is a change.
    assert comparable(" ") != comparable(None)
    assert comparable(" ") != comparable("")
    # A genuine fractional change and a genuine date change stay visible.
    assert comparable(20.5) != comparable(20)
    assert comparable({"$type": "date", "value": "2024-05-02"}) != comparable(
        {"$type": "datetime", "value": "2024-05-01T00:00:00"}
    )
    assert comparable("2024-05-01") != comparable(
        {"$type": "date", "value": "2024-05-01"}
    )
    # A timestamp with a real clock time is not the same as midnight.
    assert comparable(
        {"$type": "datetime", "value": "2024-05-01T09:30:00"}
    ) != comparable({"$type": "datetime", "value": "2024-05-01T00:00:00"})


def test_diff_ignores_blank_notation_and_integral_floats():
    old = [["id", "a", "b"], [1, "", None], [2, 20.0, "x"]]
    new = [["id", "a", "b"], [1, None, None], [2, 20, "x"]]
    stats, details, truncated = diff_rows(old, new, "S")
    assert stats == {"cells": 0, "rows_added": 0, "rows_deleted": 0}
    assert details == [] and truncated is False


def test_diff_still_reports_a_cleared_cell_in_the_other_direction():
    old = [["id", "a"], [1, "棚にない"]]
    new = [["id", "a"], [1, None]]
    stats, details, _ = diff_rows(old, new, "S")
    assert stats["cells"] == 1
    assert details[0]["before"] == "棚にない" and details[0]["after"] is None
