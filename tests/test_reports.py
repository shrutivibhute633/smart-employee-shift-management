"""Unit and UI tests for Reports & Analytics helpers and Streamlit Reports page."""

from datetime import date
import sys
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

# Ensure the project root is importable when running `pytest` directly.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.database as db
from backend.shift_manager import (
    EMPLOYEE_REPORT_COLUMNS,
    STORE_REPORT_COLUMNS,
    build_employee_report,
    build_store_report,
    calculate_shift_hours,
    detect_understaffing,
    filter_shifts,
)


def _sample_shifts_df() -> pd.DataFrame:
    """Create a small realistic shifts DataFrame for report testing."""
    return pd.DataFrame(
        [
            {
                "shift_id": "SHF1",
                "employee_id": "EMP001",
                "employee_name": "Aarav Sharma",
                "department": "Customer Support",
                "store_id": "STORE-01",
                "shift_date": "2026-12-01",
                "start_time": "06:00",
                "end_time": "14:00",
                "status": "Completed",
            },
            {
                "shift_id": "SHF2",
                "employee_id": "EMP001",
                "employee_name": "Aarav Sharma",
                "department": "Customer Support",
                "store_id": "STORE-01",
                "shift_date": "2026-12-02",
                "start_time": "09:00",
                "end_time": "17:00",
                "status": "Completed",
            },
            {
                "shift_id": "SHF3",
                "employee_id": "EMP002",
                "employee_name": "Priya Nair",
                "department": "Sales",
                "store_id": "STORE-02",
                "shift_date": "2026-12-03",
                "start_time": "12:00",
                "end_time": "20:00",
                "status": "Scheduled",
            },
        ]
    )


def test_filter_shifts_applies_date_store_employee_and_rejects_bad_range() -> None:
    """Filters should narrow shifts consistently and catch start_date > end_date."""
    df = _sample_shifts_df()

    filtered, err = filter_shifts(
        df,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 2),
        store_ids=["STORE-01"],
        employee_ids=["EMP001"],
    )
    assert err is None
    assert list(filtered["shift_id"]) == ["SHF1", "SHF2"]

    invalid_df, invalid_err = filter_shifts(
        df,
        start_date=date(2026, 12, 5),
        end_date=date(2026, 12, 1),
    )
    assert invalid_df.empty
    assert invalid_err is not None and "Start date cannot be later than end date" in invalid_err


def test_build_employee_report_calculates_shifts_and_hours_safely() -> None:
    """Employee report should sum shifts and scheduled hours accurately."""
    df = _sample_shifts_df()
    report = build_employee_report(df)

    assert list(report.columns) == EMPLOYEE_REPORT_COLUMNS
    assert len(report) == 2

    emp1 = report[report["employee_id"] == "EMP001"].iloc[0]
    assert emp1["employee_name"] == "Aarav Sharma"
    assert emp1["department"] == "Customer Support"
    assert emp1["total_shifts"] == 2
    assert emp1["total_hours"] == 16.0

    # Empty DataFrame and invalid times should be handled safely.
    empty_report = build_employee_report(df.iloc[0:0])
    assert empty_report.empty
    assert list(empty_report.columns) == EMPLOYEE_REPORT_COLUMNS
    assert calculate_shift_hours("bad", "17:00") == 0.0
    assert calculate_shift_hours("17:00", "09:00") == 0.0


def test_build_store_report_counts_unique_employees_and_staffing_summary() -> None:
    """Store report should count unique employees (not raw shifts) and summarize shortages."""
    df = _sample_shifts_df()
    understaffed = detect_understaffing(df)
    report = build_store_report(df, understaffed)

    assert list(report.columns) == STORE_REPORT_COLUMNS
    assert len(report) == 2

    store1 = report[report["store_id"] == "STORE-01"].iloc[0]
    assert store1["total_shifts"] == 2
    assert store1["unique_employees"] == 1
    assert store1["total_hours"] == 16.0
    assert store1["understaffed_intervals"] > 0
    assert "understaffed interval" in store1["staffing_summary"]


def test_ui_reports_page_filters_charts_and_downloads(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify Reports page renders metrics, charts, CSV downloads, and handles bad dates."""
    app_file = PROJECT_ROOT / "app.py"
    db_path = tmp_path / "ui_reports.db"
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", db_path)

    at = AppTest.from_file(str(app_file)).run()
    at.sidebar.radio[0].set_value("Reports").run()

    assert [(m.label, m.value) for m in at.metric] == [
        ("Filtered Shifts", "56"),
        ("Unique Employees", "20"),
        ("Scheduling Conflicts", "4"),
        ("Understaffed Intervals", "42"),
    ]
    assert len(at.get("plotly_chart")) == 2
    assert len(at.get("download_button")) == 3

    # Filter to a single store and confirm metrics and filtered data update consistently.
    at.multiselect(key="report_store_filter").set_value(["STORE-01"]).run()
    filtered_shifts_metric = int(at.metric[0].value)
    assert 0 < filtered_shifts_metric < 56

    # Invalid date range (start > end) must show a clear error without crashing.
    at.date_input(key="report_start_date").set_value(date(2026, 12, 10)).run()
    assert any("Start date cannot be later than end date" in err.value for err in at.error)
