"""Unit tests for SQLite seeding and Employee/Shift CRUD in backend/database.py."""

import sys
from datetime import date
from pathlib import Path

from streamlit.testing.v1 import AppTest

import backend.database as db

# Ensure the project root is importable when running `pytest` directly.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.conflict_detector import detect_conflicts
from backend.database import (
    DEFAULT_SEED_CSV,
    add_employee,
    add_shift,
    delete_employee,
    delete_shift,
    get_all_employees,
    get_all_shifts,
    init_database,
    update_employee,
    update_shift,
)
from backend.shift_manager import detect_understaffing


def test_seed_from_sample_csv_once_without_duplicates_on_restart(tmp_path: Path) -> None:
    """Seeding sample_data.csv once should populate SQLite and not duplicate on restart."""
    db_path = tmp_path / "test_shift.db"

    init_database(db_path, DEFAULT_SEED_CSV)
    employees_first = get_all_employees(db_path)
    shifts_first = get_all_shifts(db_path)

    assert len(employees_first) == 20
    assert len(shifts_first) == 56

    # Delete one shift, restart init_database, and verify no duplicate/re-seed happens.
    ok, _ = delete_shift(db_path, "SHF001")
    assert ok is True

    init_database(db_path, DEFAULT_SEED_CSV)
    employees_second = get_all_employees(db_path)
    shifts_second = get_all_shifts(db_path)

    assert len(employees_second) == 20
    assert len(shifts_second) == 55


def test_employee_crud_and_duplicate_id_rejection(tmp_path: Path) -> None:
    """Test creating, reading, updating, and rejecting duplicate employees."""
    db_path = tmp_path / "emp_crud.db"
    init_database(db_path, seed_csv_path=None)

    ok, _ = add_employee(db_path, "EMP101", "Asha Verma", "Sales", "STORE-01")
    assert ok is True

    # Duplicate employee ID should fail gracefully.
    dup_ok, dup_msg = add_employee(db_path, "EMP101", "Another Person", "Sales", "STORE-02")
    assert dup_ok is False
    assert "already exists" in dup_msg

    # Missing required fields should fail gracefully.
    bad_ok, _ = add_employee(db_path, "", "No ID", "Sales", "STORE-01")
    assert bad_ok is False

    # Update employee details.
    upd_ok, _ = update_employee(db_path, "EMP101", "Asha Nair", "Operations", "STORE-02")
    assert upd_ok is True

    employees = get_all_employees(db_path)
    assert len(employees) == 1
    row = employees.iloc[0]
    assert row["employee_name"] == "Asha Nair"
    assert row["department"] == "Operations"
    assert row["home_store_id"] == "STORE-02"


def test_cannot_delete_employee_with_assigned_shifts_until_shifts_removed(
    tmp_path: Path,
) -> None:
    """Deleting an employee who still has assigned shifts must be blocked safely."""
    db_path = tmp_path / "emp_delete_guard.db"
    init_database(db_path, seed_csv_path=None)

    assert add_employee(db_path, "EMP201", "Kiran Rao", "Cashier", "STORE-01")[0] is True
    assert (
        add_shift(
            db_path,
            "SHF201",
            "EMP201",
            "STORE-01",
            "2026-12-08",
            "09:00",
            "17:00",
            "Scheduled",
        )[0]
        is True
    )

    blocked_ok, blocked_msg = delete_employee(db_path, "EMP201")
    assert blocked_ok is False
    assert "assigned shift" in blocked_msg
    assert len(get_all_employees(db_path)) == 1

    # Remove the assigned shift, then employee deletion should succeed.
    assert delete_shift(db_path, "SHF201")[0] is True
    del_ok, _ = delete_employee(db_path, "EMP201")
    assert del_ok is True
    assert get_all_employees(db_path).empty


def test_shift_crud_and_validation_rules(tmp_path: Path) -> None:
    """Test creating, updating, deleting shifts and rejecting invalid or duplicate inputs."""
    db_path = tmp_path / "shift_crud.db"
    init_database(db_path, seed_csv_path=None)
    assert add_employee(db_path, "EMP301", "Dev Mehta", "Inventory", "STORE-03")[0] is True

    # Invalid employee ID should be rejected.
    bad_emp_ok, bad_emp_msg = add_shift(
        db_path, "SHF301", "EMP999", "STORE-03", "2026-12-08", "09:00", "17:00", "Scheduled"
    )
    assert bad_emp_ok is False
    assert "does not exist" in bad_emp_msg

    # Invalid date should be rejected.
    bad_date_ok, bad_date_msg = add_shift(
        db_path, "SHF301", "EMP301", "STORE-03", "2026-02-30", "09:00", "17:00", "Scheduled"
    )
    assert bad_date_ok is False
    assert "Invalid shift date" in bad_date_msg

    # End time <= start time should be rejected.
    bad_time_ok, bad_time_msg = add_shift(
        db_path, "SHF301", "EMP301", "STORE-03", "2026-12-08", "17:00", "09:00", "Scheduled"
    )
    assert bad_time_ok is False
    assert "later than start time" in bad_time_msg

    # Valid shift insert.
    add_ok, _ = add_shift(
        db_path, "SHF301", "EMP301", "STORE-03", "2026-12-08", "09:00", "17:00", "Scheduled"
    )
    assert add_ok is True

    # Duplicate shift ID should be rejected.
    dup_ok, dup_msg = add_shift(
        db_path, "SHF301", "EMP301", "STORE-03", "2026-12-09", "09:00", "17:00", "Scheduled"
    )
    assert dup_ok is False
    assert "already exists" in dup_msg

    # Update shift.
    upd_ok, _ = update_shift(
        db_path, "SHF301", "EMP301", "STORE-04", "2026-12-08", "10:00", "18:00", "Completed"
    )
    assert upd_ok is True

    shifts = get_all_shifts(db_path)
    assert len(shifts) == 1
    row = shifts.iloc[0]
    assert row["store_id"] == "STORE-04"
    assert row["start_time"] == "10:00"
    assert row["end_time"] == "18:00"
    assert row["status"] == "Completed"
    assert row["employee_name"] == "Dev Mehta"

    # Delete shift.
    del_ok, _ = delete_shift(db_path, "SHF301")
    assert del_ok is True
    assert get_all_shifts(db_path).empty


def test_conflict_and_understaffing_work_on_sqlite_data(tmp_path: Path) -> None:
    """SQLite shifts DataFrame should feed directly into conflict and understaffing detectors."""
    db_path = tmp_path / "integration.db"
    init_database(db_path, DEFAULT_SEED_CSV)

    shifts_df = get_all_shifts(db_path)
    conflicts_df = detect_conflicts(shifts_df)
    understaffed_df = detect_understaffing(shifts_df)

    assert len(conflicts_df) == 4
    assert not understaffed_df.empty


def test_ui_employee_crud_and_delete_protection(tmp_path: Path, monkeypatch) -> None:
    """Verify Employee Add, Edit, Delete protection, and Dashboard updates via Streamlit UI."""
    app_file = PROJECT_ROOT / "app.py"
    db_path = tmp_path / "ui_employees.db"
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", db_path)

    at = AppTest.from_file(str(app_file)).run()
    assert [(m.label, m.value) for m in at.metric] == [
        ("Total Employees", "20"),
        ("Total Shifts", "56"),
        ("Scheduling Conflicts", "4"),
        ("Understaffed Shifts", "42"),
    ]

    # Add a new employee in the Employees page.
    at.sidebar.radio[0].set_value("Employees").run()
    at.text_input[0].input("EMP021")
    at.text_input[1].input("Rohan Kulkarni")
    at.text_input[2].input("Sales")
    at.text_input[3].input("STORE-01")
    at.button[0].click().run()
    assert any("EMP021" in msg.value for msg in at.success)

    # Edit the newly added employee and verify switching selects fresh values.
    at.selectbox(key="edit_emp_select").set_value("EMP021").run()
    at.text_input(key="edit_emp_name_EMP021").input("Rohan K.")
    at.text_input(key="edit_emp_dept_EMP021").input("Operations")
    at.text_input(key="edit_emp_store_EMP021").input("STORE-02")
    at.button[1].click().run()
    assert any("updated successfully" in msg.value for msg in at.success)

    employees_df = get_all_employees(db_path)
    edited = employees_df[employees_df["employee_id"] == "EMP021"].iloc[0]
    assert edited["employee_name"] == "Rohan K."
    assert edited["department"] == "Operations"
    assert edited["home_store_id"] == "STORE-02"

    # Attempting to delete EMP001 (who has assigned shifts) must be blocked in UI.
    at.selectbox(key="delete_emp_select").set_value("EMP001").run()
    at.button[2].click().run()
    assert any("assigned shift" in err.value for err in at.error)

    # Deleting EMP021 (0 assigned shifts) must succeed and update Dashboard.
    at.selectbox(key="delete_emp_select").set_value("EMP021").run()
    at.button[2].click().run()
    assert any("deleted successfully" in msg.value for msg in at.success)

    at.sidebar.radio[0].set_value("Dashboard").run()
    assert at.metric[0].value == "20"


def test_ui_shift_crud_updates_dashboard_conflicts_and_understaffing(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify Shift Add/Edit/Delete via Streamlit UI updates Dashboard, Conflicts, Understaffing."""
    app_file = PROJECT_ROOT / "app.py"
    db_path = tmp_path / "ui_shifts.db"
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", db_path)

    at = AppTest.from_file(str(app_file)).run()
    at.sidebar.radio[0].set_value("Shifts").run()

    # Add a shift that creates a new conflict for EMP001 on 2026-12-01 (already 06:00-14:00).
    at.text_input[0].input("SHF901")
    at.selectbox[0].set_value("EMP001")
    at.text_input[1].input("STORE-01")
    at.date_input[0].set_value(date(2026, 12, 1))
    at.text_input[2].input("10:00")
    at.text_input[3].input("15:00")
    at.selectbox[1].set_value("Scheduled")
    at.button[0].click().run()
    assert any("SHF901" in msg.value for msg in at.success)

    at.sidebar.radio[0].set_value("Dashboard").run()
    assert [(m.label, m.value) for m in at.metric] == [
        ("Total Employees", "20"),
        ("Total Shifts", "57"),
        ("Scheduling Conflicts", "5"),
        ("Understaffed Shifts", "42"),
    ]

    # Edit SHF901 to a non-conflicting evening shift at STORE-03 on 2026-12-01 (fills 18:00-23:00).
    at.sidebar.radio[0].set_value("Shifts").run()
    at.selectbox(key="edit_shift_select").set_value("SHF901").run()
    at.text_input(key="edit_shift_store_SHF901").input("STORE-03")
    at.text_input(key="edit_shift_start_SHF901").input("18:00")
    at.text_input(key="edit_shift_end_SHF901").input("22:00")
    at.button[1].click().run()
    assert any("updated successfully" in msg.value for msg in at.success)

    at.sidebar.radio[0].set_value("Dashboard").run()
    assert [(m.label, m.value) for m in at.metric] == [
        ("Total Employees", "20"),
        ("Total Shifts", "57"),
        ("Scheduling Conflicts", "4"),
        ("Understaffed Shifts", "41"),
    ]

    # Delete SHF901 via UI and confirm metrics return to baseline.
    at.sidebar.radio[0].set_value("Shifts").run()
    at.selectbox(key="delete_shift_select").set_value("SHF901").run()
    at.button[2].click().run()
    assert any("deleted successfully" in msg.value for msg in at.success)

    at.sidebar.radio[0].set_value("Dashboard").run()
    assert [(m.label, m.value) for m in at.metric] == [
        ("Total Employees", "20"),
        ("Total Shifts", "56"),
        ("Scheduling Conflicts", "4"),
        ("Understaffed Shifts", "42"),
    ]
