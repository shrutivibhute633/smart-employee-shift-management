"""SQLite database management, strict input validation, and secure CSV import."""

from contextlib import closing
from datetime import datetime
import io
import logging
from pathlib import Path
import re
import sqlite3

import pandas as pd

from backend.conflict_detector import format_minutes, parse_time_to_minutes


logger = logging.getLogger("smart_shift_management")
if not logger.handlers:
    logger.addHandler(logging.NullHandler())

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "shift_management.db"
DEFAULT_SEED_CSV = PROJECT_ROOT / "data" / "sample_data.csv"

VALID_SHIFT_STATUSES = ("Scheduled", "Completed", "Pending")
MAX_CSV_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB upload limit

# Strict allow-list patterns to reject malformed, blank, or injection-like strings.
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{2,32}$")
_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,99}$")
_DEPT_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9 &/-]{1,59}$")

EMPLOYEE_COLUMNS = [
    "employee_id",
    "employee_name",
    "department",
    "home_store_id",
    "assigned_shifts",
]

SHIFT_COLUMNS = [
    "shift_id",
    "employee_id",
    "employee_name",
    "department",
    "store_id",
    "shift_date",
    "start_time",
    "end_time",
    "status",
]


def _clean_str(value: object) -> str:
    """Convert an arbitrary value to a stripped string, treating None/NaN as empty."""
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _get_connection(db_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection with foreign-key enforcement enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_database(
    db_path: Path = DEFAULT_DB_PATH,
    seed_csv_path: Path | None = DEFAULT_SEED_CSV,
) -> None:
    """Create tables if missing and seed initial records from sample_data.csv once."""
    with closing(_get_connection(db_path)) as conn:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS employees (
                    employee_id TEXT PRIMARY KEY,
                    employee_name TEXT NOT NULL,
                    department TEXT NOT NULL,
                    home_store_id TEXT NOT NULL DEFAULT ''
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shifts (
                    shift_id TEXT PRIMARY KEY,
                    employee_id TEXT NOT NULL,
                    store_id TEXT NOT NULL,
                    shift_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    status TEXT NOT NULL,
                    FOREIGN KEY (employee_id)
                        REFERENCES employees (employee_id)
                        ON DELETE RESTRICT
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

            if seed_csv_path is not None and seed_csv_path.is_file():
                _seed_from_csv_once(conn, seed_csv_path)

    logger.info("Database initialized successfully.")


def _seed_from_csv_once(conn: sqlite3.Connection, seed_csv_path: Path) -> None:
    """Import sample_data.csv into SQLite only if initial seeding has not yet run."""
    already_seeded = conn.execute(
        "SELECT value FROM app_metadata WHERE key = 'seeded_from_sample_csv';"
    ).fetchone()
    if already_seeded is not None:
        return

    try:
        df = pd.read_csv(seed_csv_path, dtype=str, keep_default_na=False)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        logger.warning("Initial seed CSV could not be read.")
        return

    required = set(SHIFT_COLUMNS)
    if df.empty or not required.issubset(df.columns):
        return

    # Insert unique employees first so foreign keys on shifts succeed.
    seen_employees: set[str] = set()
    for _, row in df.iterrows():
        emp_id = _clean_str(row["employee_id"])
        if not emp_id or emp_id in seen_employees:
            continue
        seen_employees.add(emp_id)
        conn.execute(
            """
            INSERT OR IGNORE INTO employees (employee_id, employee_name, department, home_store_id)
            VALUES (?, ?, ?, ?);
            """,
            (
                emp_id,
                _clean_str(row["employee_name"]),
                _clean_str(row["department"]),
                _clean_str(row["store_id"]),
            ),
        )

    for _, row in df.iterrows():
        conn.execute(
            """
            INSERT OR IGNORE INTO shifts (
                shift_id, employee_id, store_id, shift_date, start_time, end_time, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                _clean_str(row["shift_id"]),
                _clean_str(row["employee_id"]),
                _clean_str(row["store_id"]),
                _clean_str(row["shift_date"]),
                _clean_str(row["start_time"]),
                _clean_str(row["end_time"]),
                _clean_str(row["status"]),
            ),
        )

    conn.execute(
        """
        INSERT OR REPLACE INTO app_metadata (key, value)
        VALUES ('seeded_from_sample_csv', 'true');
        """
    )
    logger.info("Initial sample CSV seeded into SQLite.")


def _validate_employee_fields(
    employee_id: object,
    employee_name: object,
    department: object,
    home_store_id: object = "",
) -> tuple[dict[str, str] | None, str | None]:
    """Validate and normalize employee inputs using strict allow-list patterns."""
    clean_id = _clean_str(employee_id)
    clean_name = _clean_str(employee_name)
    clean_dept = _clean_str(department)
    clean_store = _clean_str(home_store_id)

    if not clean_id or not clean_name or not clean_dept:
        return None, "Employee ID, Name, and Department are required."

    if not _ID_PATTERN.match(clean_id):
        return (
            None,
            "Invalid Employee ID. Use 2–32 letters, numbers, hyphens (-), or underscores (_).",
        )

    if not _NAME_PATTERN.match(clean_name):
        return (
            None,
            "Invalid Employee Name. Use 2–100 letters (spaces, dots, hyphens, apostrophes allowed).",
        )

    if not _DEPT_PATTERN.match(clean_dept):
        return (
            None,
            "Invalid Department. Use 2–60 letters or numbers (spaces, &, -, / allowed).",
        )

    if clean_store and not _ID_PATTERN.match(clean_store):
        return (
            None,
            "Invalid Home Store ID. Use 2–32 letters, numbers, hyphens (-), or underscores (_).",
        )

    return {
        "employee_id": clean_id,
        "employee_name": clean_name,
        "department": clean_dept,
        "home_store_id": clean_store,
    }, None


def _validate_shift_fields(
    shift_id: object,
    employee_id: object,
    store_id: object,
    shift_date: object,
    start_time: object,
    end_time: object,
    status: object,
) -> tuple[dict[str, str] | None, str | None]:
    """Validate and normalize shift input fields before creating or updating a shift."""
    clean_shift_id = _clean_str(shift_id)
    clean_emp_id = _clean_str(employee_id)
    clean_store_id = _clean_str(store_id)
    clean_date = _clean_str(shift_date)
    clean_status = _clean_str(status)

    if not all([clean_shift_id, clean_emp_id, clean_store_id, clean_date, clean_status]):
        return None, "Shift ID, Employee ID, Store ID, Date, and Status are all required."

    if not _ID_PATTERN.match(clean_shift_id):
        return (
            None,
            "Invalid Shift ID. Use 2–32 letters, numbers, hyphens (-), or underscores (_).",
        )

    if not _ID_PATTERN.match(clean_emp_id):
        return (
            None,
            "Invalid Employee ID. Use 2–32 letters, numbers, hyphens (-), or underscores (_).",
        )

    if not _ID_PATTERN.match(clean_store_id):
        return (
            None,
            "Invalid Store ID. Use 2–32 letters, numbers, hyphens (-), or underscores (_).",
        )

    try:
        parsed_date = datetime.strptime(clean_date, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return None, f"Invalid shift date '{clean_date}'. Expected YYYY-MM-DD format."

    start_min = parse_time_to_minutes(start_time)
    end_min = parse_time_to_minutes(end_time)
    if start_min is None or end_min is None:
        return None, "Invalid start or end time. Expected 24-hour HH:MM format."

    if start_min >= end_min:
        return None, "End time must be later than start time."

    if clean_status not in VALID_SHIFT_STATUSES:
        allowed = ", ".join(VALID_SHIFT_STATUSES)
        return None, f"Invalid status '{clean_status}'. Choose one of: {allowed}."

    return {
        "shift_id": clean_shift_id,
        "employee_id": clean_emp_id,
        "store_id": clean_store_id,
        "shift_date": parsed_date,
        "start_time": format_minutes(start_min),
        "end_time": format_minutes(end_min),
        "status": clean_status,
    }, None


def get_all_employees(db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    """Return all employees along with their count of assigned shifts."""
    with closing(_get_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT
                e.employee_id,
                e.employee_name,
                e.department,
                e.home_store_id,
                COUNT(s.shift_id) AS assigned_shifts
            FROM employees e
            LEFT JOIN shifts s ON e.employee_id = s.employee_id
            GROUP BY e.employee_id, e.employee_name, e.department, e.home_store_id
            ORDER BY e.employee_id ASC;
            """
        ).fetchall()

    if not rows:
        return pd.DataFrame(columns=EMPLOYEE_COLUMNS)

    return pd.DataFrame([dict(row) for row in rows], columns=EMPLOYEE_COLUMNS)


def add_employee(
    db_path: Path,
    employee_id: str,
    employee_name: str,
    department: str,
    home_store_id: str = "",
) -> tuple[bool, str]:
    """Create a new employee record after validating required fields and uniqueness."""
    cleaned, err = _validate_employee_fields(
        employee_id, employee_name, department, home_store_id
    )
    if err is not None or cleaned is None:
        return False, err or "Invalid employee data."

    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                existing = conn.execute(
                    "SELECT 1 FROM employees WHERE employee_id = ?;",
                    (cleaned["employee_id"],),
                ).fetchone()
                if existing is not None:
                    return False, f"Employee ID '{cleaned['employee_id']}' already exists."

                conn.execute(
                    """
                    INSERT INTO employees (employee_id, employee_name, department, home_store_id)
                    VALUES (?, ?, ?, ?);
                    """,
                    (
                        cleaned["employee_id"],
                        cleaned["employee_name"],
                        cleaned["department"],
                        cleaned["home_store_id"],
                    ),
                )
    except sqlite3.IntegrityError:
        return False, f"Employee ID '{cleaned['employee_id']}' already exists."
    except sqlite3.Error as exc:
        logger.error("Database error while adding employee (%s).", type(exc).__name__)
        return False, "Unable to save employee due to a database error. Please try again."

    logger.info("Employee record created.")
    return True, f"Employee '{cleaned['employee_id']}' ({cleaned['employee_name']}) added successfully."


def update_employee(
    db_path: Path,
    employee_id: str,
    employee_name: str,
    department: str,
    home_store_id: str = "",
) -> tuple[bool, str]:
    """Update an existing employee's name, department, and home store."""
    cleaned, err = _validate_employee_fields(
        employee_id, employee_name, department, home_store_id
    )
    if err is not None or cleaned is None:
        return False, err or "Invalid employee data."

    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                cursor = conn.execute(
                    """
                    UPDATE employees
                    SET employee_name = ?, department = ?, home_store_id = ?
                    WHERE employee_id = ?;
                    """,
                    (
                        cleaned["employee_name"],
                        cleaned["department"],
                        cleaned["home_store_id"],
                        cleaned["employee_id"],
                    ),
                )
                if cursor.rowcount == 0:
                    return False, f"Employee '{cleaned['employee_id']}' was not found."
    except sqlite3.Error as exc:
        logger.error("Database error while updating employee (%s).", type(exc).__name__)
        return False, "Unable to update employee due to a database error. Please try again."

    logger.info("Employee record updated.")
    return True, f"Employee '{cleaned['employee_id']}' updated successfully."


def delete_employee(db_path: Path, employee_id: str) -> tuple[bool, str]:
    """Delete an employee only if they have no assigned shifts."""
    clean_id = _clean_str(employee_id)
    if not clean_id or not _ID_PATTERN.match(clean_id):
        return False, "Valid Employee ID is required."

    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                exists = conn.execute(
                    "SELECT 1 FROM employees WHERE employee_id = ?;",
                    (clean_id,),
                ).fetchone()
                if exists is None:
                    return False, f"Employee '{clean_id}' was not found."

                shift_count_row = conn.execute(
                    "SELECT COUNT(*) AS count FROM shifts WHERE employee_id = ?;",
                    (clean_id,),
                ).fetchone()
                assigned_count = int(shift_count_row["count"])
                if assigned_count > 0:
                    return (
                        False,
                        f"Cannot delete employee '{clean_id}' because they still have "
                        f"{assigned_count} assigned shift(s). Delete or reassign their shifts first.",
                    )

                conn.execute(
                    "DELETE FROM employees WHERE employee_id = ?;",
                    (clean_id,),
                )
    except sqlite3.IntegrityError:
        return (
            False,
            f"Cannot delete employee '{clean_id}' because they still have assigned shifts.",
        )
    except sqlite3.Error as exc:
        logger.error("Database error while deleting employee (%s).", type(exc).__name__)
        return False, "Unable to delete employee due to a database error. Please try again."

    logger.info("Employee record deleted.")
    return True, f"Employee '{clean_id}' deleted successfully."


def get_all_shifts(db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    """Return all shifts joined with employee name and department."""
    with closing(_get_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT
                s.shift_id,
                s.employee_id,
                e.employee_name,
                e.department,
                s.store_id,
                s.shift_date,
                s.start_time,
                s.end_time,
                s.status
            FROM shifts s
            JOIN employees e ON s.employee_id = e.employee_id
            ORDER BY s.shift_date DESC, s.start_time DESC, s.shift_id DESC;
            """
        ).fetchall()

    if not rows:
        return pd.DataFrame(columns=SHIFT_COLUMNS)

    return pd.DataFrame([dict(row) for row in rows], columns=SHIFT_COLUMNS)


def add_shift(
    db_path: Path,
    shift_id: str,
    employee_id: str,
    store_id: str,
    shift_date: str,
    start_time: str,
    end_time: str,
    status: str = "Scheduled",
) -> tuple[bool, str]:
    """Validate and insert a new shift record into SQLite."""
    cleaned, err = _validate_shift_fields(
        shift_id, employee_id, store_id, shift_date, start_time, end_time, status
    )
    if err is not None or cleaned is None:
        return False, err or "Invalid shift data."

    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                if conn.execute(
                    "SELECT 1 FROM shifts WHERE shift_id = ?;",
                    (cleaned["shift_id"],),
                ).fetchone():
                    return False, f"Shift ID '{cleaned['shift_id']}' already exists."

                if not conn.execute(
                    "SELECT 1 FROM employees WHERE employee_id = ?;",
                    (cleaned["employee_id"],),
                ).fetchone():
                    return (
                        False,
                        f"Employee ID '{cleaned['employee_id']}' does not exist. "
                        "Add the employee first.",
                    )

                conn.execute(
                    """
                    INSERT INTO shifts (
                        shift_id, employee_id, store_id, shift_date, start_time, end_time, status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        cleaned["shift_id"],
                        cleaned["employee_id"],
                        cleaned["store_id"],
                        cleaned["shift_date"],
                        cleaned["start_time"],
                        cleaned["end_time"],
                        cleaned["status"],
                    ),
                )
    except sqlite3.IntegrityError:
        return False, "Could not save shift because it violates a uniqueness or employee rule."
    except sqlite3.Error as exc:
        logger.error("Database error while adding shift (%s).", type(exc).__name__)
        return False, "Unable to save shift due to a database error. Please try again."

    logger.info("Shift record created.")
    return True, f"Shift '{cleaned['shift_id']}' added successfully."


def update_shift(
    db_path: Path,
    shift_id: str,
    employee_id: str,
    store_id: str,
    shift_date: str,
    start_time: str,
    end_time: str,
    status: str,
) -> tuple[bool, str]:
    """Validate and update an existing shift record."""
    cleaned, err = _validate_shift_fields(
        shift_id, employee_id, store_id, shift_date, start_time, end_time, status
    )
    if err is not None or cleaned is None:
        return False, err or "Invalid shift data."

    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                if not conn.execute(
                    "SELECT 1 FROM shifts WHERE shift_id = ?;",
                    (cleaned["shift_id"],),
                ).fetchone():
                    return False, f"Shift '{cleaned['shift_id']}' was not found."

                if not conn.execute(
                    "SELECT 1 FROM employees WHERE employee_id = ?;",
                    (cleaned["employee_id"],),
                ).fetchone():
                    return (
                        False,
                        f"Employee ID '{cleaned['employee_id']}' does not exist.",
                    )

                conn.execute(
                    """
                    UPDATE shifts
                    SET employee_id = ?, store_id = ?, shift_date = ?,
                        start_time = ?, end_time = ?, status = ?
                    WHERE shift_id = ?;
                    """,
                    (
                        cleaned["employee_id"],
                        cleaned["store_id"],
                        cleaned["shift_date"],
                        cleaned["start_time"],
                        cleaned["end_time"],
                        cleaned["status"],
                        cleaned["shift_id"],
                    ),
                )
    except sqlite3.Error as exc:
        logger.error("Database error while updating shift (%s).", type(exc).__name__)
        return False, "Unable to update shift due to a database error. Please try again."

    logger.info("Shift record updated.")
    return True, f"Shift '{cleaned['shift_id']}' updated successfully."


def delete_shift(db_path: Path, shift_id: str) -> tuple[bool, str]:
    """Delete an existing shift by its shift ID."""
    clean_id = _clean_str(shift_id)
    if not clean_id or not _ID_PATTERN.match(clean_id):
        return False, "Valid Shift ID is required."

    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                cursor = conn.execute(
                    "DELETE FROM shifts WHERE shift_id = ?;",
                    (clean_id,),
                )
                if cursor.rowcount == 0:
                    return False, f"Shift '{clean_id}' was not found."
    except sqlite3.Error as exc:
        logger.error("Database error while deleting shift (%s).", type(exc).__name__)
        return False, "Unable to delete shift due to a database error. Please try again."

    logger.info("Shift record deleted.")
    return True, f"Shift '{clean_id}' deleted successfully."


def import_shifts_from_csv(
    db_path: Path,
    raw_bytes: bytes,
    filename: str,
    max_bytes: int = MAX_CSV_UPLOAD_BYTES,
) -> tuple[bool, str, list[str]]:
    """Safely validate and import shift records from an uploaded CSV file.

    Rejects non-CSV files, empty/oversized/malformed files, missing columns,
    duplicate shift IDs, and invalid row values without executing any file content.
    """
    clean_filename = _clean_str(filename)
    if not clean_filename.lower().endswith(".csv"):
        logger.warning("CSV upload rejected: invalid file extension.")
        return False, "Invalid file type. Only .csv files are accepted.", []

    if not raw_bytes:
        logger.warning("CSV upload rejected: empty file.")
        return False, "The uploaded CSV file is empty.", []

    if len(raw_bytes) > max_bytes:
        max_mb = round(max_bytes / (1024 * 1024), 2)
        logger.warning("CSV upload rejected: file exceeded size limit.")
        return (
            False,
            f"Uploaded file is too large. Maximum allowed size is {max_mb} MB.",
            [],
        )

    try:
        df = pd.read_csv(io.BytesIO(raw_bytes), dtype=str, keep_default_na=False)
    except (
        pd.errors.EmptyDataError,
        pd.errors.ParserError,
        UnicodeDecodeError,
        ValueError,
    ):
        logger.warning("CSV upload rejected: malformed CSV content.")
        return False, "Could not parse the uploaded file as a valid UTF-8 CSV.", []

    missing_columns = [col for col in SHIFT_COLUMNS if col not in df.columns]
    if missing_columns:
        missing_text = ", ".join(missing_columns)
        return False, f"Invalid CSV format. Missing required columns: {missing_text}", []

    if df.empty:
        return False, "The uploaded CSV contains headers but no shift rows.", []

    valid_rows: list[tuple[dict[str, str], dict[str, str]]] = []
    rejected_reasons: list[str] = []
    seen_shift_ids: set[str] = set()

    for row_num, (_, row) in enumerate(df.iterrows(), start=2):
        emp_data, emp_err = _validate_employee_fields(
            row.get("employee_id"),
            row.get("employee_name"),
            row.get("department"),
            row.get("store_id"),
        )
        if emp_err is not None or emp_data is None:
            rejected_reasons.append(f"Row {row_num}: {emp_err}")
            continue

        shift_data, shift_err = _validate_shift_fields(
            row.get("shift_id"),
            row.get("employee_id"),
            row.get("store_id"),
            row.get("shift_date"),
            row.get("start_time"),
            row.get("end_time"),
            row.get("status"),
        )
        if shift_err is not None or shift_data is None:
            rejected_reasons.append(f"Row {row_num}: {shift_err}")
            continue

        if shift_data["shift_id"] in seen_shift_ids:
            rejected_reasons.append(
                f"Row {row_num}: Duplicate Shift ID '{shift_data['shift_id']}' inside CSV."
            )
            continue

        seen_shift_ids.add(shift_data["shift_id"])
        valid_rows.append((emp_data, shift_data))

    if not valid_rows:
        return False, "No valid shift records found in the uploaded CSV.", rejected_reasons

    imported_count = 0
    try:
        with closing(_get_connection(db_path)) as conn:
            with conn:
                for emp_data, shift_data in valid_rows:
                    existing_shift = conn.execute(
                        "SELECT 1 FROM shifts WHERE shift_id = ?;",
                        (shift_data["shift_id"],),
                    ).fetchone()
                    if existing_shift is not None:
                        rejected_reasons.append(
                            f"Shift '{shift_data['shift_id']}': Already exists in database."
                        )
                        continue

                    conn.execute(
                        """
                        INSERT OR IGNORE INTO employees (
                            employee_id, employee_name, department, home_store_id
                        )
                        VALUES (?, ?, ?, ?);
                        """,
                        (
                            emp_data["employee_id"],
                            emp_data["employee_name"],
                            emp_data["department"],
                            emp_data["home_store_id"],
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO shifts (
                            shift_id, employee_id, store_id, shift_date, start_time, end_time, status
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            shift_data["shift_id"],
                            shift_data["employee_id"],
                            shift_data["store_id"],
                            shift_data["shift_date"],
                            shift_data["start_time"],
                            shift_data["end_time"],
                            shift_data["status"],
                        ),
                    )
                    imported_count += 1
    except sqlite3.Error as exc:
        logger.error("Database error during CSV import (%s).", type(exc).__name__)
        return (
            False,
            "Unable to import CSV due to a database error. Existing records were preserved.",
            rejected_reasons,
        )

    if imported_count == 0:
        return False, "No new shifts were imported from the CSV.", rejected_reasons

    logger.info("CSV import completed (%d shift(s) added).", imported_count)
    return True, f"Successfully imported {imported_count} shift(s) from CSV.", rejected_reasons
