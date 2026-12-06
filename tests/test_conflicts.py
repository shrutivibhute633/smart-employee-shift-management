"""Unit tests for shift conflict detection in backend/conflict_detector.py."""

import sys
from pathlib import Path

import pandas as pd

# Ensure the project root is importable when running `pytest` directly.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.conflict_detector import CONFLICT_COLUMNS, detect_conflicts


def _make_shifts(rows: list[dict[str, object]]) -> pd.DataFrame:
    """Build a shift DataFrame with standard columns from concise test rows."""
    return pd.DataFrame(rows)


def test_detects_overlapping_shifts_for_same_employee_and_date() -> None:
    """Overlapping shifts for one employee on the same date should be flagged."""
    df = _make_shifts(
        [
            {
                "shift_id": "SHF009",
                "employee_id": "EMP001",
                "employee_name": "Aarav Sharma",
                "shift_date": "2026-12-02",
                "start_time": "09:00",
                "end_time": "17:00",
            },
            {
                "shift_id": "SHF010",
                "employee_id": "EMP001",
                "employee_name": "Aarav Sharma",
                "shift_date": "2026-12-02",
                "start_time": "13:00",
                "end_time": "21:00",
            },
        ]
    )

    conflicts = detect_conflicts(df)

    assert len(conflicts) == 1
    row = conflicts.iloc[0]
    assert row["employee_id"] == "EMP001"
    assert row["employee_name"] == "Aarav Sharma"
    assert row["shift_date"] == "2026-12-02"
    assert row["shift_1_id"] == "SHF009"
    assert row["shift_2_id"] == "SHF010"
    assert row["overlap_range"] == "13:00–17:00"


def test_non_overlapping_shifts_same_employee_same_date_are_not_flagged() -> None:
    """Shifts with a gap between them on the same day should not conflict."""
    df = _make_shifts(
        [
            {
                "shift_id": "SHF101",
                "employee_id": "EMP002",
                "employee_name": "Priya Nair",
                "shift_date": "2026-12-03",
                "start_time": "06:00",
                "end_time": "10:00",
            },
            {
                "shift_id": "SHF102",
                "employee_id": "EMP002",
                "employee_name": "Priya Nair",
                "shift_date": "2026-12-03",
                "start_time": "12:00",
                "end_time": "16:00",
            },
        ]
    )

    conflicts = detect_conflicts(df)

    assert conflicts.empty
    assert list(conflicts.columns) == CONFLICT_COLUMNS


def test_adjacent_shifts_are_not_flagged_as_conflicts() -> None:
    """Back-to-back shifts (09:00-13:00 and 13:00-17:00) must not conflict."""
    df = _make_shifts(
        [
            {
                "shift_id": "SHF201",
                "employee_id": "EMP003",
                "employee_name": "Rohan Verma",
                "shift_date": "2026-12-04",
                "start_time": "09:00",
                "end_time": "13:00",
            },
            {
                "shift_id": "SHF202",
                "employee_id": "EMP003",
                "employee_name": "Rohan Verma",
                "shift_date": "2026-12-04",
                "start_time": "13:00",
                "end_time": "17:00",
            },
        ]
    )

    conflicts = detect_conflicts(df)

    assert conflicts.empty


def test_same_time_for_different_employees_is_not_flagged() -> None:
    """Different employees working identical hours on the same day do not conflict."""
    df = _make_shifts(
        [
            {
                "shift_id": "SHF301",
                "employee_id": "EMP001",
                "employee_name": "Aarav Sharma",
                "shift_date": "2026-12-01",
                "start_time": "09:00",
                "end_time": "17:00",
            },
            {
                "shift_id": "SHF302",
                "employee_id": "EMP002",
                "employee_name": "Priya Nair",
                "shift_date": "2026-12-01",
                "start_time": "09:00",
                "end_time": "17:00",
            },
        ]
    )

    conflicts = detect_conflicts(df)

    assert conflicts.empty


def test_same_employee_same_time_on_different_dates_is_not_flagged() -> None:
    """Same hours for one employee on two different dates must not conflict."""
    df = _make_shifts(
        [
            {
                "shift_id": "SHF401",
                "employee_id": "EMP004",
                "employee_name": "Ananya Iyer",
                "shift_date": "2026-12-01",
                "start_time": "09:00",
                "end_time": "17:00",
            },
            {
                "shift_id": "SHF402",
                "employee_id": "EMP004",
                "employee_name": "Ananya Iyer",
                "shift_date": "2026-12-02",
                "start_time": "09:00",
                "end_time": "17:00",
            },
        ]
    )

    conflicts = detect_conflicts(df)

    assert conflicts.empty


def test_handles_invalid_and_missing_time_values_safely() -> None:
    """Rows with missing/invalid times or reversed ranges should be skipped safely."""
    df = _make_shifts(
        [
            {
                "shift_id": "SHF501",
                "employee_id": "EMP005",
                "employee_name": "Vikram Patel",
                "shift_date": "2026-12-05",
                "start_time": None,
                "end_time": "14:00",
            },
            {
                "shift_id": "SHF502",
                "employee_id": "EMP005",
                "employee_name": "Vikram Patel",
                "shift_date": "2026-12-05",
                "start_time": "bad-time",
                "end_time": "16:00",
            },
            {
                "shift_id": "SHF503",
                "employee_id": "EMP005",
                "employee_name": "Vikram Patel",
                "shift_date": "2026-12-05",
                "start_time": "18:00",
                "end_time": "10:00",  # Invalid: start_time after end_time
            },
            {
                "shift_id": "SHF504",
                "employee_id": "EMP005",
                "employee_name": "Vikram Patel",
                "shift_date": "2026-12-05",
                "start_time": "09:00",
                "end_time": "15:00",
            },
            {
                "shift_id": "SHF505",
                "employee_id": "EMP005",
                "employee_name": "Vikram Patel",
                "shift_date": "2026-12-05",
                "start_time": "12:00",
                "end_time": "18:00",
            },
        ]
    )

    conflicts = detect_conflicts(df)

    assert len(conflicts) == 1
    assert conflicts.iloc[0]["shift_1_id"] == "SHF504"
    assert conflicts.iloc[0]["shift_2_id"] == "SHF505"
    assert conflicts.iloc[0]["overlap_range"] == "12:00–15:00"
