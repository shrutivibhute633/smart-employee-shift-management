# Smart Employee Shift Management System

A Python and Streamlit web application for managing employee rosters, scheduling work shifts, detecting double-bookings, identifying understaffed store time windows, and generating interactive analytics and CSV reports backed by SQLite.

---

## 1. Project Overview

The **Smart Employee Shift Management System** helps store managers and operations teams organize employee shifts across multiple store locations and departments from a single browser-based dashboard. It replaces manual spreadsheet tracking with a structured SQLite database, automated scheduling checks, validated CSV bulk imports, and interactive visual reports.

---

## 2. Problem Statement

Managing employee schedules manually across spreadsheets creates common operational problems:
- **Double-booking:** An employee may accidentally be assigned two overlapping shifts on the same day across the same or different stores.
- **Hidden understaffing:** Raw shift counts can look sufficient while specific time windows (morning, afternoon, or evening) lack enough unique staff on duty, especially if overlapping shifts double-count the same person.
- **Data inconsistency:** Manual edits in spreadsheets can introduce missing employee IDs, invalid dates/times, reversed hours (`end_time <= start_time`), or duplicate shift IDs.
- **Slow reporting:** Summarizing total hours per employee, store coverage, conflicts, and shortages manually takes time and is prone to human error.

---

## 3. Proposed Solution

This application solves those problems with a modular Python backend and a Streamlit multi-page UI:
1. **Centralized SQLite Storage:** Automatically creates tables and imports `data/sample_data.csv` once on first startup, then uses SQLite as the single source of truth.
2. **Safe CRUD Operations:** Provides validated forms to add, view, edit, and delete employees and shifts while enforcing foreign-key integrity.
3. **Automated Conflict Detection:** Flags overlapping shifts for the same employee on the same date while allowing back-to-back (adjacent) shifts.
4. **Configurable Understaffing Analysis:** Measures unique scheduled employees per store, date, and operating time interval against configurable minimum staffing thresholds.
5. **Filterable Reports & Exports:** Generates employee-wise, store-wise, conflict, and understaffing reports with Plotly bar charts and one-click CSV downloads.
6. **Input & CSV Security:** Enforces strict allow-list validation, parameterized SQL queries, sanitized error messages, privacy-safe logging, and safe CSV upload handling.

---

## 4. Key Features

- **Live Executive Dashboard:** Displays **Total Employees**, **Total Shifts**, **Scheduling Conflicts**, **Understaffed Shifts**, and a **Recent Shifts** table pulled directly from SQLite.
- **Employee Management (CRUD):** View all employees with assigned shift counts, add new employees, edit details, and safely block deletion of employees who still have assigned shifts.
- **Shift Management (CRUD) & CSV Import:** View all shifts, create/edit/delete shifts with strict field validation, and bulk-import shifts from `.csv` files with row-level validation.
- **Scheduling Conflict Detector:** Highlights overlapping shift pairs (`employee_id`, `employee_name`, date, both shift IDs, shift timings, and exact overlapping time range).
- **Understaffing Analyzer:** Checks staffing coverage across `06:00-12:00`, `12:00-18:00`, and `18:00-23:00` intervals per store and date, with in-memory UI controls to test custom minimum thresholds.
- **Reports & Analytics:** Filter by start/end date, store, and employee; view Plotly bar charts (shifts by store and department); inspect 4 summary report tabs; and download 3 filtered CSV reports.

---

## 5. Technology Stack

| Technology | Role in This Project | Why It Is Used |
|---|---|---|
| **Python 3 (`3.14.4`)** | Core programming language | Clean, readable syntax with built-in libraries (`sqlite3`, `datetime`, `re`, `logging`, `pathlib`). |
| **Streamlit (`>=1.68.0`)** | Web UI framework | Builds multi-page dashboards, forms, tables, file uploaders, and CSV download buttons using pure Python. |
| **SQLite3** (built-in) | Relational database | Lightweight, zero-setup local database supporting primary keys, foreign keys, and parameterized SQL queries. |
| **Pandas (`>=2.3.3`)** | Data manipulation | Reads CSV files, sorts/filters DataFrames, and aggregates employee and store shift summaries cleanly. |
| **Plotly (`>=7.2.0`)** | Interactive charts | Renders interactive bar charts for shifts by store and shifts by department inside Streamlit. |
| **Pytest (`>=9.2.0`)** | Automated testing | Runs unit, integration, security, and Streamlit UI (`AppTest`) tests reliably after changes. |

---

## 6. System Architecture

The project separates the user interface (`app.py`) from business logic and data persistence (`backend/`):

```text
+-----------------------------------------------------------------------+
|                        Streamlit UI (app.py)                          |
|  Sidebar Navigation: Dashboard | Employees | Shifts | Conflicts |     |
|                      Understaffing | Reports                          |
+-------------------+--------------------+--------------------+---------+
                    |                    |                    |
                    v                    v                    v
+-----------------------+  +-----------------------+  +-----------------------+
|  backend/database.py  |  | conflict_detector.py  |  |   shift_manager.py    |
|  - Schema & CSV seed  |  | - Time parsing        |  | - Interval coverage   |
|  - Input validation   |  | - Same-employee       |  | - Understaffing rules |
|  - Employee/Shift CRUD|  |   overlap detection   |  | - Filtering & reports |
|  - Safe CSV import    |  +-----------------------+  +-----------------------+
+-----------+-----------+
            |
            v
+-----------------------+        +-----------------------+
| data/shift_management |<-------|  data/sample_data.csv |
|        .db (SQLite)   | seed   |   (Initial Seed Only) |
+-----------------------+ once   +-----------------------+
```

---

## 7. Project Folder Structure

```text
smart_shift_management/
├── .gitignore                        # Excludes .venv, __pycache__, .pytest_cache, etc.
├── README.md                         # Project documentation
├── requirements.txt                  # Python dependencies (Streamlit, Pandas, Plotly, Pytest)
├── app.py                            # Main Streamlit application & multi-page UI
├── assets/                           # Reserved folder for static assets (images/icons)
├── backend/
│   ├── __init__.py                   # Marks backend/ as a Python package
│   ├── conflict_detector.py          # Overlapping shift detection & time helpers
│   ├── database.py                   # SQLite schema, seeding, validation, CRUD & CSV import
│   └── shift_manager.py              # Understaffing detection, filtering & report builders
├── data/
│   ├── sample_data.csv               # Initial practice dataset (20 employees, 56 shifts)
│   └── shift_management.db           # SQLite database (auto-created on first app startup)
└── tests/
    ├── test_conflicts.py             # Conflict detection unit tests
    ├── test_database_crud.py         # SQLite seeding, CRUD & Streamlit UI tests
    ├── test_reports.py               # Filtering, aggregation & Reports UI tests
    ├── test_security_validation.py   # Injection, CSV security, FK & logging tests
    └── test_understaffing.py         # Understaffing rules & edge-case tests
```

---

## 8. SQLite Database Schema and Relationships

Managed in `backend/database.py`, every connection enables `PRAGMA foreign_keys = ON;`. Three tables are created automatically if they do not exist:

1. **`employees`**
   - `employee_id` (`TEXT PRIMARY KEY`) — Unique identifier (e.g., `EMP001`).
   - `employee_name` (`TEXT NOT NULL`) — Employee full name.
   - `department` (`TEXT NOT NULL`) — Assigned department.
   - `home_store_id` (`TEXT NOT NULL DEFAULT ''`) — Optional primary store ID.

2. **`shifts`**
   - `shift_id` (`TEXT PRIMARY KEY`) — Unique shift identifier (e.g., `SHF001`).
   - `employee_id` (`TEXT NOT NULL`) — **Foreign Key** referencing `employees(employee_id)` with `ON DELETE RESTRICT`.
   - `store_id` (`TEXT NOT NULL`) — Store where the shift takes place.
   - `shift_date` (`TEXT NOT NULL`) — Shift date in `YYYY-MM-DD` format.
   - `start_time` (`TEXT NOT NULL`) — 24-hour start time (`HH:MM`).
   - `end_time` (`TEXT NOT NULL`) — 24-hour end time (`HH:MM`).
   - `status` (`TEXT NOT NULL`) — One of `Scheduled`, `Completed`, or `Pending`.

3. **`app_metadata`**
   - `key` (`TEXT PRIMARY KEY`), `value` (`TEXT NOT NULL`) — Tracks `seeded_from_sample_csv = 'true'` so `data/sample_data.csv` is imported **only once** and never duplicated on subsequent app restarts.

**Relationship Rule:** Because `shifts.employee_id` references `employees.employee_id` with `ON DELETE RESTRICT`, a shift cannot point to a non-existent employee, and an employee with existing shifts cannot be deleted until their shifts are reassigned or removed.

---

## 9. Employee and Shift CRUD Explanation

**CRUD** stands for **Create, Read, Update, Delete**:

- **Employee CRUD (`backend/database.py` & `Employees` page):**
  - **Create (`add_employee`):** Validates `employee_id`, `employee_name`, `department`, and optional `home_store_id`, rejecting blanks, malformed characters, and duplicate IDs.
  - **Read (`get_all_employees`):** Joins `employees` with `shifts` (`LEFT JOIN`) to show every employee alongside their `assigned_shifts` count.
  - **Update (`update_employee`):** Edits an existing employee's name, department, and home store (updating joined shift displays automatically).
  - **Delete (`delete_employee`):** Checks `COUNT(*) FROM shifts WHERE employee_id = ?`; if `assigned_shifts > 0`, blocks deletion with an explanatory message.

- **Shift CRUD (`backend/database.py` & `Shifts` page):**
  - **Create (`add_shift`):** Validates `shift_id`, `employee_id` (must exist in `employees`), `store_id`, `shift_date` (`YYYY-MM-DD`), `start_time`/`end_time` (`HH:MM`, with `end_time > start_time`), and `status`; rejects duplicate `shift_id`s.
  - **Read (`get_all_shifts`):** Joins `shifts` with `employees` to return `shift_id`, `employee_id`, `employee_name`, `department`, `store_id`, `shift_date`, `start_time`, `end_time`, and `status`.
  - **Update (`update_shift`):** Validates and updates any existing shift's employee, store, date, hours, or status.
  - **Delete (`delete_shift`):** Removes a shift by `shift_id` and immediately refreshes metrics, conflicts, and understaffing views.

---

## 10. Conflict Detection Logic

Implemented in `backend/conflict_detector.py` (`detect_conflicts`):
1. **Safe Parsing:** Converts `HH:MM` (or `HH:MM:SS`) time strings into minutes since midnight (`parse_time_to_minutes`) and skips rows with missing/invalid employee IDs, dates, times, or `start_time >= end_time`.
2. **Grouping:** Groups valid shifts by `(employee_id, shift_date)` so shifts belonging to **different employees** or **different dates** are never flagged against each other.
3. **Overlap Calculation:** For each pair `(first, second)` sorted by start time:
   - `overlap_start = max(first.start_min, second.start_min)`
   - `overlap_end = min(first.end_min, second.end_min)`
   - A conflict is flagged **only when `overlap_start < overlap_end`**.
   - **Adjacent shifts** (such as `09:00–13:00` and `13:00–17:00`) have `overlap_start == overlap_end` (`780 == 780`), so they are **not** flagged.
4. **Output:** Returns `employee_id`, `employee_name`, `shift_date`, `shift_1_id`, `shift_2_id`, `shift_1_time`, `shift_2_time`, and `overlap_range`.

---

## 11. Understaffing Detection Logic

Implemented in `backend/shift_manager.py` (`detect_understaffing`):
1. **Configurable Sample Staffing Requirements:** Uses `SAMPLE_STAFFING_REQUIREMENTS` (clearly labelled practice defaults—not customer-specific rules) or a custom dictionary passed by the caller or the **Understaffing** page's in-memory UI controls:
   - Sample daily intervals: `06:00-12:00`, `12:00-18:00`, and `18:00-23:00`.
   - Store-specific thresholds (e.g., `STORE-01` requires `3, 3, 2`; `STORE-02` requires `2, 2, 2`; `STORE-03` and `STORE-04` require `2, 2, 1`; any unlisted store uses `"default"` `2, 2, 1`).
2. **Unique Employee Counting:** Groups valid shifts by `(store_id, shift_date)`. For each configured interval, collects a Python `set` of `employee_id`s whose shift overlaps `[interval_start, interval_end)` (`max(shift_start, interval_start) < min(shift_end, interval_end)`).
   - Multiple overlapping shifts for the **same employee** at the same store and date count as **1 unique employee**, not multiple staff.
3. **Shortage Reporting:** Whenever `actual_employees < required_employees`, outputs `store_id`, `shift_date`, `time_interval`, `required_employees`, `actual_employees`, and `shortage_count`.

---

## 12. Reports and Analytics

Implemented in `backend/shift_manager.py` and `render_reports_page` in `app.py`:
- **Consistent Filters (`filter_shifts`):** Filter by **Start Date**, **End Date**, **Store Filter**, and **Employee Filter**. Invalid date ranges (`start_date > end_date`) and empty matches display friendly messages without crashing.
- **Summary Metrics:** Displays **Filtered Shifts**, **Unique Employees**, **Scheduling Conflicts**, and **Understaffed Intervals**.
- **Visual Analytics (Plotly):** Two interactive Plotly bar charts (`Shifts by Store` and `Shifts by Department`).
- **Four Report Views:**
  1. **Employee-wise Report (`build_employee_report`):** `employee_id`, `employee_name`, `department`, `total_shifts`, and `total_hours`.
  2. **Store-wise Report (`build_store_report`):** `store_id`, `total_shifts`, `unique_employees`, `total_hours`, `understaffed_intervals`, and `staffing_summary`.
  3. **Conflict Report:** Reuses `detect_conflicts` on the filtered shifts.
  4. **Understaffing Report:** Reuses `detect_understaffing` on the filtered shifts.
- **CSV Downloads:** Three `st.download_button` exports (`filtered_shifts_report.csv`, `scheduling_conflicts_report.csv`, and `understaffing_report.csv`) matching the active filters.

---

## 13. Security and CSV Validation

Implemented in `backend/database.py` and `app.py`:
- **Strict Allow-List Input Validation:** Rejects blank inputs, invalid lengths, SQL injection tokens, and HTML/script tags using `_ID_PATTERN` (`^[A-Za-z0-9_-]{2,32}$`), `_NAME_PATTERN`, and `_DEPT_PATTERN`.
- **CSV Upload Security (`import_shifts_from_csv`):**
  - Verifies `.csv` file extension and rejects empty or oversized files (`MAX_CSV_UPLOAD_BYTES = 2 MB`).
  - Parses CSV bytes safely as plain strings (`dtype=str`, `keep_default_na=False`) without executing uploaded content.
  - Checks all 9 required columns and validates every row before insertion, rejecting invalid rows and duplicate `shift_id`s with row-level reasons while preserving existing records.
- **Database Security:** Uses `?` parameterized SQL queries everywhere, enables `PRAGMA foreign_keys = ON;`, and logs exception class names safely without exposing database file paths or internal SQLite errors in the UI.
- **Privacy & Secrets:** No passwords, tokens, or API keys are hardcoded; logs (`smart_shift_management` logger) record operational events without logging employee names or IDs.

---

## 14. Installation Instructions for macOS

1. **Confirm Python 3 and Git are installed** in Terminal:
   ```zsh
   python3 --version
   git --version
   ```
   *(Built and verified on macOS with Python 3.14.4 and Git 2.48.1.)*

2. **Navigate into the project folder:**
   ```zsh
   cd /path/to/smart_shift_management
   ```

---

## 15. Virtual Environment Setup

Create and activate an isolated Python virtual environment named `.venv`:

```zsh
python3 -m venv .venv
source .venv/bin/activate
```

When activated, your terminal prompt begins with `(.venv)`. To exit the environment later, run `deactivate`.

---

## 16. Dependency Installation

With `(.venv)` active, install the project packages listed in `requirements.txt`:

```zsh
pip install -r requirements.txt
```

Installed packages (`requirements.txt`):
- `streamlit>=1.68.0`
- `pandas>=2.3.3`
- `plotly>=7.2.0`
- `pytest>=9.2.0`

---

## 17. How to Run the Streamlit Application

Make sure your virtual environment is activated and you are inside `smart_shift_management/`, then run:

```zsh
streamlit run app.py
```

Streamlit will start a local web server and open the application in your browser (typically at `http://localhost:8501`). On first launch, `data/shift_management.db` is created automatically and seeded once from `data/sample_data.csv`.

---

## 18. How to Execute Pytest Tests

Run the full automated test suite from the `smart_shift_management/` folder:

```zsh
pytest -v
```

*(Or without activating the environment first: `.venv/bin/pytest -v`.)*

The test suite covers 27 automated tests across 5 files:
- `tests/test_conflicts.py` — Overlapping, non-overlapping, adjacent, cross-employee, cross-date, and invalid-time cases.
- `tests/test_understaffing.py` — Sufficient staffing, shortages, overlapping-shift unique counting, multi-store rules, and invalid dates/times.
- `tests/test_database_crud.py` — One-time CSV seeding, Employee & Shift CRUD, delete protection, and end-to-end Streamlit UI (`AppTest`) flows.
- `tests/test_reports.py` — Date/store/employee filters, employee/store aggregations, Plotly charts, CSV downloads, and invalid date handling.
- `tests/test_security_validation.py` — SQL/XSS injection rejection, CSV upload security, foreign-key enforcement, error sanitization, and privacy-safe logging.

---

## 19. Sample Data Description

`data/sample_data.csv` provides fictional practice data used **only for initial one-time seeding** into SQLite:
- **Columns (9):** `shift_id`, `employee_id`, `employee_name`, `department`, `store_id`, `shift_date`, `start_time`, `end_time`, `status`.
- **Scale & Variety:** 56 sample shift rows across 20 unique fictional employee IDs (`EMP001`–`EMP020`), 4 store IDs (`STORE-01`–`STORE-04`), 5 departments (`Customer Support`, `Sales`, `Inventory`, `Cashier`, `Operations`), 7 dates (`2026-12-01` through `2026-12-07`), multiple shift timings (`06:00`–`14:00`, `09:00`–`17:00`, `11:00`–`19:00`, `14:00`–`22:00`, `15:00`–`23:00`, etc.), and statuses (`Completed`, `Scheduled`, `Pending`).
- **Built-in Test Scenarios:** Includes 4 intentional same-employee overlapping shift pairs (for testing conflict detection) and varied staff counts per store/time window (for testing understaffing detection).

---

## 20. Current Limitations and Future Improvements

### Current Limitations
- **No user authentication or role-based access control:** Any local user with access to the running app can view and modify employees and shifts.
- **Same-day shift windows:** Time validation currently requires `start_time < end_time` on the same calendar date (overnight shifts crossing midnight, such as `22:00–06:00`, are not supported yet).
- **In-memory understaffing thresholds:** Custom staffing thresholds adjusted on the **Understaffing** page apply only during the current session and reset on reload (default sample rules live in `backend/shift_manager.py`).
- **Local single-file SQLite storage:** Designed for local practice use rather than concurrent multi-user cloud deployments.

### Future Improvements
- Add user login and role-based permissions (Manager vs. Viewer).
- Persist store-specific staffing requirements in a dedicated SQLite configuration table.
- Support overnight shifts spanning two calendar dates and employee weekly hour limits / overtime warnings.
- Add pre-save conflict warnings inside the Add/Edit Shift forms before submitting.
- Containerize and deploy the application to a cloud platform with automated backups.
