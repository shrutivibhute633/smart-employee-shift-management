"""Security, validation, CSV upload, and error-handling tests."""

import logging
import sqlite3
import sys
from pathlib import Path

# Ensure the project root is importable when running `pytest` directly.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.database import (
    _get_connection,
    add_employee,
    add_shift,
    delete_employee,
    get_all_employees,
    get_all_shifts,
    import_shifts_from_csv,
    init_database,
)


def test_rejects_sql_injection_and_malformed_inputs_without_harming_db(
    tmp_path: Path,
) -> None:
    """Injection-like strings and malformed inputs must be rejected safely."""
    db_path = tmp_path / "sec_inputs.db"
    init_database(db_path, seed_csv_path=None)
    assert add_employee(db_path, "EMP001", "Aarav Sharma", "Sales", "STORE-01")[0] is True

    # SQL injection / XSS attempts in employee fields.
    assert add_employee(db_path, "EMP1'; DROP TABLE employees;--", "Bob", "Sales")[0] is False
    assert add_employee(db_path, "EMP002", "<script>alert(1)</script>", "Sales")[0] is False
    assert add_employee(db_path, "EMP002", "Bob Smith", "Sales; DROP TABLE shifts;")[0] is False
    assert add_employee(db_path, "EMP002", "Bob Smith", "Sales", "STORE 01!")[0] is False

    # SQL injection / malformed inputs in shift fields.
    assert (
        add_shift(
            db_path,
            "SHF1 OR 1=1",
            "EMP001",
            "STORE-01",
            "2026-12-08",
            "09:00",
            "17:00",
            "Scheduled",
        )[0]
        is False
    )
    assert (
        add_shift(
            db_path,
            "SHF001",
            "EMP001",
            "STORE-01; --",
            "2026-12-08",
            "09:00",
            "17:00",
            "Scheduled",
        )[0]
        is False
    )

    # Original valid employee record must remain untouched.
    employees = get_all_employees(db_path)
    assert len(employees) == 1
    assert employees.iloc[0]["employee_id"] == "EMP001"


def test_csv_upload_rejects_invalid_file_types_empty_oversized_and_malformed(
    tmp_path: Path,
) -> None:
    """CSV importer must reject non-CSV, empty, oversized, malformed, and missing-column files."""
    db_path = tmp_path / "sec_csv_types.db"
    init_database(db_path, seed_csv_path=None)

    ok_ext, msg_ext, _ = import_shifts_from_csv(db_path, b"a,b\n1,2\n", "payload.exe")
    assert ok_ext is False
    assert "Only .csv files" in msg_ext

    ok_empty, msg_empty, _ = import_shifts_from_csv(db_path, b"", "shifts.csv")
    assert ok_empty is False
    assert "empty" in msg_empty.lower()

    ok_big, msg_big, _ = import_shifts_from_csv(
        db_path, b"x" * 1024, "big.csv", max_bytes=512
    )
    assert ok_big is False
    assert "too large" in msg_big.lower()

    ok_bad_bytes, msg_bad_bytes, _ = import_shifts_from_csv(
        db_path, b"\xff\xfe\x00\x00", "corrupt.csv"
    )
    assert ok_bad_bytes is False
    assert "valid UTF-8 CSV" in msg_bad_bytes

    ok_cols, msg_cols, _ = import_shifts_from_csv(
        db_path, b"shift_id,employee_id\nSHF1,EMP1\n", "missing_cols.csv"
    )
    assert ok_cols is False
    assert "Missing required columns" in msg_cols


def test_csv_upload_rejects_invalid_rows_duplicates_and_preserves_existing_records(
    tmp_path: Path,
) -> None:
    """Valid CSV rows import cleanly while invalid/duplicate rows are rejected with reasons."""
    db_path = tmp_path / "sec_csv_rows.db"
    init_database(db_path, seed_csv_path=None)
    assert add_employee(db_path, "EMP001", "Aarav Sharma", "Sales", "STORE-01")[0] is True
    assert (
        add_shift(
            db_path, "SHF001", "EMP001", "STORE-01", "2026-12-01", "09:00", "17:00", "Scheduled"
        )[0]
        is True
    )

    csv_content = (
        "shift_id,employee_id,employee_name,department,store_id,shift_date,start_time,end_time,status\n"
        # Duplicate of existing DB shift SHF001:
        "SHF001,EMP001,Aarav Sharma,Sales,STORE-01,2026-12-01,10:00,18:00,Scheduled\n"
        # Invalid time (end <= start):
        "SHF002,EMP001,Aarav Sharma,Sales,STORE-01,2026-12-02,17:00,09:00,Scheduled\n"
        # Script/injection in employee name:
        "SHF003,EMP002,<script>bad</script>,Sales,STORE-01,2026-12-02,09:00,17:00,Scheduled\n"
        # Valid new shift for new employee EMP003:
        "SHF004,EMP003,Neha Gupta,Sales,STORE-02,2026-12-03,09:00,17:00,Scheduled\n"
        # Duplicate SHF004 inside the same CSV:
        "SHF004,EMP003,Neha Gupta,Sales,STORE-02,2026-12-04,09:00,17:00,Scheduled\n"
    ).encode("utf-8")

    ok, msg, rejected = import_shifts_from_csv(db_path, csv_content, "batch.csv")
    assert ok is True
    assert "imported 1 shift(s)" in msg
    assert len(rejected) == 4

    shifts = get_all_shifts(db_path)
    assert sorted(shifts["shift_id"].tolist()) == ["SHF001", "SHF004"]
    # Existing SHF001 must remain unmodified (still 09:00-17:00).
    shf1 = shifts[shifts["shift_id"] == "SHF001"].iloc[0]
    assert shf1["start_time"] == "09:00"
    assert shf1["end_time"] == "17:00"


def test_foreign_key_constraints_and_error_sanitization(tmp_path: Path) -> None:
    """Foreign keys must be enforced and internal DB paths must never leak in error messages."""
    db_path = tmp_path / "sec_fk.db"
    init_database(db_path, seed_csv_path=None)

    conn = _get_connection(db_path)
    try:
        fk_enabled = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert fk_enabled == 1

        # Direct SQL insert with non-existent employee_id must fail due to FOREIGN KEY.
        try:
            conn.execute(
                """
                INSERT INTO shifts (
                    shift_id, employee_id, store_id, shift_date, start_time, end_time, status
                ) VALUES ('SHFX', 'MISSING_EMP', 'STORE-01', '2026-12-01', '09:00', '17:00', 'Scheduled');
                """
            )
            assert False, "Expected sqlite3.IntegrityError for missing foreign key"
        except sqlite3.IntegrityError:
            pass
    finally:
        conn.close()

    # Pointing CRUD at a directory instead of a DB file must return a safe generic error.
    bad_db_dir = tmp_path / "not_a_file"
    bad_db_dir.mkdir()
    ok, msg = delete_employee(bad_db_dir, "EMP001")
    assert ok is False
    assert str(bad_db_dir) not in msg
    assert "sqlite" not in msg.lower()


def test_logging_does_not_expose_sensitive_employee_details(
    tmp_path: Path, caplog
) -> None:
    """Operational logs must not record employee names or IDs."""
    db_path = tmp_path / "sec_logs.db"
    init_database(db_path, seed_csv_path=None)

    with caplog.at_level(logging.INFO, logger="smart_shift_management"):
        add_employee(db_path, "EMP777", "Secret Employee Name", "Operations", "STORE-01")
        add_shift(
            db_path, "SHF777", "EMP777", "STORE-01", "2026-12-08", "09:00", "17:00", "Scheduled"
        )

    combined_logs = " ".join(record.getMessage() for record in caplog.records)
    assert "Secret Employee Name" not in combined_logs
    assert "EMP777" not in combined_logs
    assert "SHF777" not in combined_logs
