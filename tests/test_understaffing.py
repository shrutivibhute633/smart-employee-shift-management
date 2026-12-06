"""Unit tests for understaffing detection in backend/shift_manager.py."""

import sys
from pathlib import Path

import pandas as pd

# Ensure the project root is importable when running `pytest` directly.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.shift_manager import UNDERSTAFFING_COLUMNS, detect_understaffing


def test_sufficient_staffing_returns_no_understaffed_intervals() -> None:
    """Intervals meeting or exceeding required unique employees should not be flagged."""
    df = pd.DataFrame(
        [
            {
                "shift_id": "SHF001",
                "employee_id": "EMP001",
                "store_id": "STORE-01",
                "shift_date": "2026-12-01",
                "start_time": "06:00",
                "end_time": "14:00",
            },
            {
                "shift_id": "SHF002",
                "employee_id": "EMP002",
                "store_id": "STORE-01",
                "shift_date": "2026-12-01",
                "start_time": "09:00",
                "end_time": "17:00",
            },
        ]
    )
    requirements = {"STORE-01": {"06:00-12:00": 2, "12:00-18:00": 2}}

    result = detect_understaffing(df, staffing_requirements=requirements)

    assert result.empty
    assert list(result.columns) == UNDERSTAFFING_COLUMNS


def test_insufficient_staffing_reports_exact_shortage() -> None:
    """Intervals below the configured minimum should return store, date, interval, and shortage."""
    df = pd.DataFrame(
        [
            {
                "shift_id": "SHF010",
                "employee_id": "EMP001",
                "store_id": "STORE-01",
                "shift_date": "2026-12-02",
                "start_time": "06:00",
                "end_time": "14:00",
            }
        ]
    )
    requirements = {"STORE-01": {"06:00-12:00": 3, "18:00-23:00": 2}}

    result = detect_understaffing(df, staffing_requirements=requirements)

    assert len(result) == 2

    morning = result[result["time_interval"] == "06:00-12:00"].iloc[0]
    assert morning["store_id"] == "STORE-01"
    assert morning["shift_date"] == "2026-12-02"
    assert morning["required_employees"] == 3
    assert morning["actual_employees"] == 1
    assert morning["shortage_count"] == 2

    evening = result[result["time_interval"] == "18:00-23:00"].iloc[0]
    assert evening["required_employees"] == 2
    assert evening["actual_employees"] == 0
    assert evening["shortage_count"] == 2


def test_overlapping_shifts_for_same_employee_count_as_one_unique_employee() -> None:
    """Two overlapping shifts for the same employee must not inflate staffing count."""
    df = pd.DataFrame(
        [
            {
                "shift_id": "SHF025",
                "employee_id": "EMP005",
                "store_id": "STORE-02",
                "shift_date": "2026-12-04",
                "start_time": "06:00",
                "end_time": "14:00",
            },
            {
                "shift_id": "SHF026",
                "employee_id": "EMP005",
                "store_id": "STORE-02",
                "shift_date": "2026-12-04",
                "start_time": "08:00",
                "end_time": "16:00",
            },
        ]
    )
    requirements = {"STORE-02": {"06:00-12:00": 2}}

    result = detect_understaffing(df, staffing_requirements=requirements)

    assert len(result) == 1
    row = result.iloc[0]
    assert row["required_employees"] == 2
    assert row["actual_employees"] == 1
    assert row["shortage_count"] == 1


def test_different_stores_use_their_own_requirements_and_default_fallback() -> None:
    """Different stores should be evaluated separately with store-specific or default rules."""
    df = pd.DataFrame(
        [
            {
                "shift_id": "SHF030",
                "employee_id": "EMP001",
                "store_id": "STORE-01",
                "shift_date": "2026-12-05",
                "start_time": "09:00",
                "end_time": "17:00",
            },
            {
                "shift_id": "SHF031",
                "employee_id": "EMP002",
                "store_id": "STORE-03",
                "shift_date": "2026-12-05",
                "start_time": "09:00",
                "end_time": "17:00",
            },
            {
                "shift_id": "SHF032",
                "employee_id": "EMP003",
                "store_id": "STORE-99",
                "shift_date": "2026-12-05",
                "start_time": "09:00",
                "end_time": "17:00",
            },
        ]
    )
    requirements = {
        "default": {"09:00-17:00": 2},
        "STORE-01": {"09:00-17:00": 3},
        "STORE-03": {"09:00-17:00": 1},
    }

    result = detect_understaffing(df, staffing_requirements=requirements)

    # STORE-03 meets its requirement of 1; STORE-01 (short 2) and STORE-99 (default 2, short 1) flag.
    assert list(result["store_id"]) == ["STORE-01", "STORE-99"]
    assert list(result["shortage_count"]) == [2, 1]


def test_handles_invalid_dates_and_times_safely() -> None:
    """Rows with invalid dates, missing times, or reversed hours should be skipped safely."""
    df = pd.DataFrame(
        [
            {
                "shift_id": "SHF040",
                "employee_id": "EMP001",
                "store_id": "STORE-01",
                "shift_date": "not-a-date",
                "start_time": "06:00",
                "end_time": "14:00",
            },
            {
                "shift_id": "SHF041",
                "employee_id": "EMP002",
                "store_id": "STORE-01",
                "shift_date": "2026-12-06",
                "start_time": None,
                "end_time": "14:00",
            },
            {
                "shift_id": "SHF042",
                "employee_id": "EMP003",
                "store_id": "STORE-01",
                "shift_date": "2026-12-06",
                "start_time": "18:00",
                "end_time": "10:00",  # Invalid: start_time after end_time
            },
            {
                "shift_id": "SHF043",
                "employee_id": "EMP004",
                "store_id": "STORE-01",
                "shift_date": "2026-12-06",
                "start_time": "06:00",
                "end_time": "14:00",
            },
        ]
    )
    requirements = {"STORE-01": {"06:00-12:00": 2}}

    result = detect_understaffing(df, staffing_requirements=requirements)

    assert len(result) == 1
    assert result.iloc[0]["shift_date"] == "2026-12-06"
    assert result.iloc[0]["actual_employees"] == 1
    assert result.iloc[0]["shortage_count"] == 1
