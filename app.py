"""Streamlit application for the Smart Employee Shift Management System."""

from datetime import date, datetime
from pathlib import Path
import sqlite3

import pandas as pd
import plotly.express as px
import streamlit as st

from backend.conflict_detector import detect_conflicts
from backend.database import (
    DEFAULT_DB_PATH,
    DEFAULT_SEED_CSV,
    MAX_CSV_UPLOAD_BYTES,
    VALID_SHIFT_STATUSES,
    add_employee,
    add_shift,
    delete_employee,
    delete_shift,
    get_all_employees,
    get_all_shifts,
    import_shifts_from_csv,
    init_database,
    logger,
    update_employee,
    update_shift,
)
from backend.shift_manager import (
    SAMPLE_STAFFING_REQUIREMENTS,
    build_employee_report,
    build_store_report,
    detect_understaffing,
    filter_shifts,
)


CONFLICT_COLUMN_CONFIG = {
    "employee_id": "Employee ID",
    "employee_name": "Employee Name",
    "shift_date": "Date",
    "shift_1_id": "First Shift ID",
    "shift_2_id": "Second Shift ID",
    "shift_1_time": "First Shift Time",
    "shift_2_time": "Second Shift Time",
    "overlap_range": "Overlapping Time Range",
}

UNDERSTAFFING_COLUMN_CONFIG = {
    "store_id": "Store ID",
    "shift_date": "Date",
    "time_interval": "Time Interval",
    "required_employees": "Required Employees",
    "actual_employees": "Actual Employees",
    "shortage_count": "Shortage",
}


def _show_flash(session_key: str) -> None:
    """Display and clear a one-time success message saved before st.rerun()."""
    message = st.session_state.pop(session_key, None)
    if message:
        st.success(message)


def _handle_mutation_result(session_key: str, success: bool, message: str) -> None:
    """Show an error immediately or save success feedback and refresh the UI."""
    if success:
        st.session_state[session_key] = message
        st.rerun()
    else:
        st.error(message)


def _load_employees_safely(db_path: Path) -> pd.DataFrame | None:
    """Read employees from SQLite and display a clear error if database access fails."""
    try:
        return get_all_employees(db_path)
    except sqlite3.Error as exc:
        logger.error("Failed to load employees (%s).", type(exc).__name__)
        st.error("Unable to load employee records right now. Please try again.")
        return None


def _load_shifts_safely(db_path: Path) -> pd.DataFrame | None:
    """Read shifts from SQLite and display a clear error if database access fails."""
    try:
        return get_all_shifts(db_path)
    except sqlite3.Error as exc:
        logger.error("Failed to load shifts (%s).", type(exc).__name__)
        st.error("Unable to load shift records right now. Please try again.")
        return None


def get_recent_shifts(df: pd.DataFrame, limit: int = 10) -> pd.DataFrame:
    """Return the most recent shifts sorted by shift_date and start_time descending."""
    if df.empty:
        return df

    sorted_df = df.copy()
    sorted_df["_parsed_date"] = pd.to_datetime(
        sorted_df["shift_date"], format="mixed", errors="coerce"
    )
    sorted_df = sorted_df.sort_values(
        by=["_parsed_date", "start_time", "shift_id"],
        ascending=[False, False, False],
    )
    return sorted_df.drop(columns=["_parsed_date"]).head(limit)


def render_dashboard(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Display the main Dashboard view powered by SQLite database records."""
    st.subheader("Welcome to Smart Employee Shift Management System")
    st.write(
        "Use this dashboard to monitor staffing levels, manage employees and shifts, "
        "and spot scheduling conflicts or understaffed intervals at a glance."
    )

    st.divider()

    employees_df = _load_employees_safely(db_path)
    shifts_df = _load_shifts_safely(db_path)
    if employees_df is None or shifts_df is None:
        return

    conflicts_df = detect_conflicts(shifts_df)
    understaffed_df = detect_understaffing(shifts_df)
    recent_shifts = get_recent_shifts(shifts_df, limit=10)

    # Four summary metric cards calculated live from SQLite records.
    st.subheader("Shift Overview")
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(label="Total Employees", value=len(employees_df))

    with col2:
        st.metric(label="Total Shifts", value=len(shifts_df))

    with col3:
        st.metric(label="Scheduling Conflicts", value=len(conflicts_df))

    with col4:
        st.metric(
            label="Understaffed Shifts",
            value=len(understaffed_df),
            help="Store, date, and time intervals below the sample minimum staffing requirements.",
        )

    st.divider()

    st.subheader("Recent Shifts")
    if recent_shifts.empty:
        st.info("No shift records in the database yet. Add shifts on the Shifts page.")
        return

    st.caption(f"Showing the {len(recent_shifts)} most recent shifts from the SQLite database.")
    st.dataframe(recent_shifts, hide_index=True)


def render_employees_page(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Display the employee directory and forms to add, edit, and delete employees."""
    st.subheader("Employee Management")
    st.write("View all employees and add, update, or safely remove employee records.")

    _show_flash("employee_feedback")

    employees_df = _load_employees_safely(db_path)
    if employees_df is None:
        return

    st.markdown("### Employee List")
    if employees_df.empty:
        st.info("No employees found in the database yet.")
    else:
        st.dataframe(
            employees_df,
            hide_index=True,
            column_config={
                "employee_id": "Employee ID",
                "employee_name": "Employee Name",
                "department": "Department",
                "home_store_id": "Home Store",
                "assigned_shifts": "Assigned Shifts",
            },
        )

    st.divider()

    tab_add, tab_edit, tab_delete = st.tabs(
        ["Add Employee", "Edit Employee", "Delete Employee"]
    )

    with tab_add:
        with st.form("add_employee_form"):
            new_emp_id = st.text_input("Employee ID*", placeholder="e.g., EMP021")
            new_emp_name = st.text_input("Employee Name*", placeholder="e.g., Rohan Kulkarni")
            new_department = st.text_input("Department*", placeholder="e.g., Sales")
            new_home_store = st.text_input("Home Store ID", placeholder="e.g., STORE-01")
            submitted_add = st.form_submit_button("Add Employee")

        if submitted_add:
            success, message = add_employee(
                db_path, new_emp_id, new_emp_name, new_department, new_home_store
            )
            _handle_mutation_result("employee_feedback", success, message)

    with tab_edit:
        if employees_df.empty:
            st.info("No employees available to edit.")
        else:
            employee_labels = {
                row["employee_id"]: f"{row['employee_id']} — {row['employee_name']}"
                for _, row in employees_df.iterrows()
            }
            selected_emp_id = st.selectbox(
                "Select Employee to Edit",
                options=list(employee_labels.keys()),
                format_func=lambda emp_id: employee_labels[emp_id],
                key="edit_emp_select",
            )
            current = employees_df[employees_df["employee_id"] == selected_emp_id].iloc[0]

            with st.form("edit_employee_form"):
                edited_name = st.text_input(
                    "Employee Name*",
                    value=str(current["employee_name"]),
                    key=f"edit_emp_name_{selected_emp_id}",
                )
                edited_dept = st.text_input(
                    "Department*",
                    value=str(current["department"]),
                    key=f"edit_emp_dept_{selected_emp_id}",
                )
                edited_store = st.text_input(
                    "Home Store ID",
                    value=str(current["home_store_id"]),
                    key=f"edit_emp_store_{selected_emp_id}",
                )
                submitted_edit = st.form_submit_button("Save Changes")

            if submitted_edit:
                success, message = update_employee(
                    db_path, selected_emp_id, edited_name, edited_dept, edited_store
                )
                _handle_mutation_result("employee_feedback", success, message)

    with tab_delete:
        st.info(
            "Safety rule: An employee who still has assigned shifts cannot be deleted. "
            "Reassign or delete their shifts on the Shifts page first."
        )
        if employees_df.empty:
            st.info("No employees available to delete.")
        else:
            delete_labels = {
                row["employee_id"]: (
                    f"{row['employee_id']} — {row['employee_name']} "
                    f"({row['assigned_shifts']} shift(s))"
                )
                for _, row in employees_df.iterrows()
            }
            del_emp_id = st.selectbox(
                "Select Employee to Delete",
                options=list(delete_labels.keys()),
                format_func=lambda emp_id: delete_labels[emp_id],
                key="delete_emp_select",
            )
            if st.button("Delete Employee", type="primary"):
                success, message = delete_employee(db_path, del_emp_id)
                _handle_mutation_result("employee_feedback", success, message)


def render_shifts_page(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Display all shifts and forms to add, edit, and delete shifts."""
    st.subheader("Shift Management")
    st.write("View scheduled shifts and add, edit, or delete shift assignments.")

    _show_flash("shift_feedback")

    employees_df = _load_employees_safely(db_path)
    shifts_df = _load_shifts_safely(db_path)
    if employees_df is None or shifts_df is None:
        return

    st.markdown("### All Shifts")
    if shifts_df.empty:
        st.info("No shifts found in the database yet.")
    else:
        st.dataframe(
            shifts_df,
            hide_index=True,
            column_config={
                "shift_id": "Shift ID",
                "employee_id": "Employee ID",
                "employee_name": "Employee Name",
                "department": "Department",
                "store_id": "Store ID",
                "shift_date": "Date",
                "start_time": "Start Time",
                "end_time": "End Time",
                "status": "Status",
            },
        )

    st.divider()

    tab_add, tab_edit, tab_delete, tab_import = st.tabs(
        ["Add Shift", "Edit Shift", "Delete Shift", "Import CSV"]
    )

    employee_labels = {
        row["employee_id"]: f"{row['employee_id']} — {row['employee_name']}"
        for _, row in employees_df.iterrows()
    }

    with tab_add:
        if employees_df.empty:
            st.warning("Please add at least one employee before creating a shift.")
        else:
            with st.form("add_shift_form"):
                new_shift_id = st.text_input("Shift ID*", placeholder="e.g., SHF057")
                new_emp_id = st.selectbox(
                    "Employee*",
                    options=list(employee_labels.keys()),
                    format_func=lambda emp_id: employee_labels[emp_id],
                )
                new_store_id = st.text_input("Store ID*", placeholder="e.g., STORE-01")
                new_date = st.date_input("Shift Date*", value=date(2026, 12, 8))
                col_start, col_end = st.columns(2)
                with col_start:
                    new_start = st.text_input(
                        "Start Time (HH:MM)*",
                        value="09:00",
                        help="24-hour format, e.g., 09:00 or 14:30.",
                    )
                with col_end:
                    new_end = st.text_input(
                        "End Time (HH:MM)*",
                        value="17:00",
                        help="24-hour format, must be later than start time.",
                    )
                new_status = st.selectbox("Status*", options=list(VALID_SHIFT_STATUSES))
                submitted_add_shift = st.form_submit_button("Add Shift")

            if submitted_add_shift:
                success, message = add_shift(
                    db_path,
                    new_shift_id,
                    new_emp_id,
                    new_store_id,
                    new_date.strftime("%Y-%m-%d"),
                    new_start,
                    new_end,
                    new_status,
                )
                _handle_mutation_result("shift_feedback", success, message)

    with tab_edit:
        if shifts_df.empty or employees_df.empty:
            st.info("No shifts available to edit.")
        else:
            shift_labels = {
                row["shift_id"]: (
                    f"{row['shift_id']} — {row['employee_name']} "
                    f"({row['shift_date']} {row['start_time']}–{row['end_time']})"
                )
                for _, row in shifts_df.iterrows()
            }
            selected_shift_id = st.selectbox(
                "Select Shift to Edit",
                options=list(shift_labels.keys()),
                format_func=lambda sid: shift_labels[sid],
                key="edit_shift_select",
            )
            current = shifts_df[shifts_df["shift_id"] == selected_shift_id].iloc[0]
            emp_ids = list(employee_labels.keys())
            default_emp_idx = (
                emp_ids.index(current["employee_id"])
                if current["employee_id"] in emp_ids
                else 0
            )
            try:
                default_date = datetime.strptime(
                    str(current["shift_date"]), "%Y-%m-%d"
                ).date()
            except ValueError:
                default_date = date.today()
            default_status_idx = (
                VALID_SHIFT_STATUSES.index(current["status"])
                if current["status"] in VALID_SHIFT_STATUSES
                else 0
            )

            with st.form("edit_shift_form"):
                edited_emp_id = st.selectbox(
                    "Employee*",
                    options=emp_ids,
                    index=default_emp_idx,
                    format_func=lambda emp_id: employee_labels[emp_id],
                    key=f"edit_shift_emp_{selected_shift_id}",
                )
                edited_store = st.text_input(
                    "Store ID*",
                    value=str(current["store_id"]),
                    key=f"edit_shift_store_{selected_shift_id}",
                )
                edited_date = st.date_input(
                    "Shift Date*",
                    value=default_date,
                    key=f"edit_shift_date_{selected_shift_id}",
                )
                col_start, col_end = st.columns(2)
                with col_start:
                    edited_start = st.text_input(
                        "Start Time (HH:MM)*",
                        value=str(current["start_time"]),
                        key=f"edit_shift_start_{selected_shift_id}",
                    )
                with col_end:
                    edited_end = st.text_input(
                        "End Time (HH:MM)*",
                        value=str(current["end_time"]),
                        key=f"edit_shift_end_{selected_shift_id}",
                    )
                edited_status = st.selectbox(
                    "Status*",
                    options=list(VALID_SHIFT_STATUSES),
                    index=default_status_idx,
                    key=f"edit_shift_status_{selected_shift_id}",
                )
                submitted_edit_shift = st.form_submit_button("Save Shift Changes")

            if submitted_edit_shift:
                success, message = update_shift(
                    db_path,
                    selected_shift_id,
                    edited_emp_id,
                    edited_store,
                    edited_date.strftime("%Y-%m-%d"),
                    edited_start,
                    edited_end,
                    edited_status,
                )
                _handle_mutation_result("shift_feedback", success, message)

    with tab_delete:
        if shifts_df.empty:
            st.info("No shifts available to delete.")
        else:
            delete_shift_labels = {
                row["shift_id"]: (
                    f"{row['shift_id']} — {row['employee_name']} "
                    f"({row['shift_date']} {row['start_time']}–{row['end_time']})"
                )
                for _, row in shifts_df.iterrows()
            }
            del_shift_id = st.selectbox(
                "Select Shift to Delete",
                options=list(delete_shift_labels.keys()),
                format_func=lambda sid: delete_shift_labels[sid],
                key="delete_shift_select",
            )
            if st.button("Delete Shift", type="primary"):
                success, message = delete_shift(db_path, del_shift_id)
                _handle_mutation_result("shift_feedback", success, message)

    with tab_import:
        max_mb = round(MAX_CSV_UPLOAD_BYTES / (1024 * 1024), 1)
        st.caption(
            f"Upload a `.csv` file (up to {max_mb} MB) containing columns: "
            "`shift_id, employee_id, employee_name, department, store_id, "
            "shift_date, start_time, end_time, status`."
        )
        uploaded_file = st.file_uploader(
            "Select Shift CSV File",
            type=["csv"],
            key="shift_csv_uploader",
        )
        if st.button("Import Valid Shifts", key="import_csv_btn"):
            if uploaded_file is None:
                st.error("Please choose a CSV file before importing.")
            else:
                success, message, rejected = import_shifts_from_csv(
                    db_path, uploaded_file.getvalue(), uploaded_file.name
                )
                if rejected:
                    preview = "\n".join(f"- {item}" for item in rejected[:10])
                    extra = (
                        f"\n- ...and {len(rejected) - 10} more rejected row(s)."
                        if len(rejected) > 10
                        else ""
                    )
                    st.warning(f"Rejected invalid or duplicate rows:\n{preview}{extra}")
                _handle_mutation_result("shift_feedback", success, message)


def render_conflicts_page(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Display detected overlapping shifts for the same employee on the same date."""
    st.subheader("Scheduling Conflicts")
    st.write(
        "This page flags pairs of shifts where the same employee is scheduled "
        "for overlapping hours on the same date."
    )

    shifts_df = _load_shifts_safely(db_path)
    if shifts_df is None:
        return

    conflicts_df = detect_conflicts(shifts_df)
    if conflicts_df.empty:
        st.success("No scheduling conflicts detected.")
        return

    st.warning(f"Detected {len(conflicts_df)} scheduling conflict(s).")
    st.dataframe(
        conflicts_df,
        hide_index=True,
        column_config=CONFLICT_COLUMN_CONFIG,
    )


def _build_configurable_requirements() -> dict[str, dict[str, int]]:
    """Render UI controls to adjust sample minimum staffing requirements in memory."""
    configured: dict[str, dict[str, int]] = {}
    with st.expander("Sample Minimum Staffing Requirements (Configurable)"):
        st.caption(
            "These are sample thresholds for practice. Adjust any store or time "
            "interval below to test how understaffing detection responds."
        )
        for store_key, interval_rules in SAMPLE_STAFFING_REQUIREMENTS.items():
            label = "Default (Fallback)" if store_key == "default" else store_key
            st.markdown(f"**{label}**")
            cols = st.columns(len(interval_rules))
            store_config: dict[str, int] = {}
            for col, (interval_name, default_min) in zip(cols, interval_rules.items()):
                with col:
                    store_config[interval_name] = int(
                        st.number_input(
                            label=interval_name,
                            min_value=1,
                            max_value=20,
                            value=default_min,
                            step=1,
                            key=f"req_{store_key}_{interval_name}",
                        )
                    )
            configured[store_key] = store_config
    return configured


def render_understaffing_page(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Display store/date/time intervals where unique scheduled staff falls short."""
    st.subheader("Understaffing Analysis")
    st.write(
        "Checks unique scheduled employees per store, date, and time interval "
        "against configurable sample minimum staffing requirements."
    )

    shifts_df = _load_shifts_safely(db_path)
    if shifts_df is None:
        return

    custom_requirements = _build_configurable_requirements()
    understaffed_df = detect_understaffing(
        shifts_df, staffing_requirements=custom_requirements
    )

    if understaffed_df.empty:
        st.success("All store intervals meet the configured minimum staffing requirements.")
        return

    st.warning(f"Detected {len(understaffed_df)} understaffed store/date/time interval(s).")
    st.dataframe(
        understaffed_df,
        hide_index=True,
        column_config=UNDERSTAFFING_COLUMN_CONFIG,
    )


def _render_shift_bar_chart(
    df: pd.DataFrame,
    group_column: str,
    x_label: str,
    title: str,
) -> None:
    """Build and display a Plotly bar chart counting shifts by a given column."""
    counts = (
        df.groupby(group_column, as_index=False)
        .agg(shift_count=("shift_id", "count"))
        .sort_values(by="shift_count", ascending=False)
    )
    fig = px.bar(
        counts,
        x=group_column,
        y="shift_count",
        color=group_column,
        text="shift_count",
        title=title,
        labels={group_column: x_label, "shift_count": "Total Shifts"},
    )
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig)


def render_reports_page(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Display filterable analytics, charts, summary reports, and CSV downloads."""
    st.subheader("Reports & Analytics")
    st.write(
        "Filter shifts by date range, store, and employee to review workload, "
        "store coverage, conflicts, understaffing, and download CSV reports."
    )

    employees_df = _load_employees_safely(db_path)
    shifts_df = _load_shifts_safely(db_path)
    if employees_df is None or shifts_df is None:
        return

    if shifts_df.empty:
        st.info("No shift records exist in the database yet. Add shifts to generate reports.")
        return

    parsed_dates = pd.to_datetime(
        shifts_df["shift_date"], format="mixed", errors="coerce"
    ).dropna()
    min_date = parsed_dates.min().date() if not parsed_dates.empty else date.today()
    max_date = parsed_dates.max().date() if not parsed_dates.empty else date.today()

    store_options = sorted(shifts_df["store_id"].dropna().astype(str).unique().tolist())
    emp_name_map = {
        str(row["employee_id"]): f"{row['employee_id']} — {row['employee_name']}"
        for _, row in employees_df.iterrows()
    }
    employee_options = sorted(emp_name_map.keys())

    # Filter bar applied consistently across metrics, charts, tables, and CSV downloads.
    st.markdown("### Report Filters")
    f_col1, f_col2, f_col3, f_col4 = st.columns(4)
    with f_col1:
        start_date = st.date_input("Start Date", value=min_date, key="report_start_date")
    with f_col2:
        end_date = st.date_input("End Date", value=max_date, key="report_end_date")
    with f_col3:
        selected_stores = st.multiselect(
            "Store Filter",
            options=store_options,
            placeholder="All stores",
            key="report_store_filter",
        )
    with f_col4:
        selected_employees = st.multiselect(
            "Employee Filter",
            options=employee_options,
            format_func=lambda emp_id: emp_name_map.get(emp_id, emp_id),
            placeholder="All employees",
            key="report_emp_filter",
        )

    filtered_shifts_df, filter_error = filter_shifts(
        shifts_df,
        start_date=start_date,
        end_date=end_date,
        store_ids=selected_stores,
        employee_ids=selected_employees,
    )
    if filter_error is not None:
        st.error(filter_error)
        return

    if filtered_shifts_df.empty:
        st.info("No shift records match the selected filters.")
        return

    conflicts_df = detect_conflicts(filtered_shifts_df)
    understaffed_df = detect_understaffing(filtered_shifts_df)
    employee_report_df = build_employee_report(filtered_shifts_df)
    store_report_df = build_store_report(filtered_shifts_df, understaffed_df)

    st.divider()

    # Summary metrics reflecting the active filters.
    m_col1, m_col2, m_col3, m_col4 = st.columns(4)
    with m_col1:
        st.metric("Filtered Shifts", len(filtered_shifts_df))
    with m_col2:
        st.metric("Unique Employees", int(filtered_shifts_df["employee_id"].nunique()))
    with m_col3:
        st.metric("Scheduling Conflicts", len(conflicts_df))
    with m_col4:
        st.metric("Understaffed Intervals", len(understaffed_df))

    st.divider()

    # Visual analytics with Plotly bar charts.
    st.markdown("### Visual Analytics")
    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        _render_shift_bar_chart(
            filtered_shifts_df,
            group_column="store_id",
            x_label="Store ID",
            title="Shifts by Store",
        )
    with chart_col2:
        _render_shift_bar_chart(
            filtered_shifts_df,
            group_column="department",
            x_label="Department",
            title="Shifts by Department",
        )

    st.divider()

    # Tabular reports organized cleanly into tabs.
    tab_emp, tab_store, tab_conflicts, tab_understaffing = st.tabs(
        [
            "Employee-wise Report",
            "Store-wise Report",
            "Conflict Report",
            "Understaffing Report",
        ]
    )

    with tab_emp:
        st.dataframe(
            employee_report_df,
            hide_index=True,
            column_config={
                "employee_id": "Employee ID",
                "employee_name": "Employee Name",
                "department": "Department",
                "total_shifts": "Assigned Shifts",
                "total_hours": "Scheduled Hours",
            },
        )

    with tab_store:
        st.dataframe(
            store_report_df,
            hide_index=True,
            column_config={
                "store_id": "Store ID",
                "total_shifts": "Total Shifts",
                "unique_employees": "Unique Employees",
                "total_hours": "Scheduled Hours",
                "understaffed_intervals": "Understaffed Intervals",
                "staffing_summary": "Staffing Summary",
            },
        )

    with tab_conflicts:
        if conflicts_df.empty:
            st.success("No scheduling conflicts in the filtered shift data.")
        else:
            st.dataframe(
                conflicts_df,
                hide_index=True,
                column_config=CONFLICT_COLUMN_CONFIG,
            )

    with tab_understaffing:
        if understaffed_df.empty:
            st.success("No understaffed intervals in the filtered shift data.")
        else:
            st.dataframe(
                understaffed_df,
                hide_index=True,
                column_config=UNDERSTAFFING_COLUMN_CONFIG,
            )

    st.divider()

    # CSV export buttons using the exact filtered DataFrames.
    st.markdown("### Download Reports (CSV)")
    dl_col1, dl_col2, dl_col3 = st.columns(3)
    with dl_col1:
        st.download_button(
            label="Download Filtered Shift Report",
            data=filtered_shifts_df.to_csv(index=False).encode("utf-8"),
            file_name="filtered_shifts_report.csv",
            mime="text/csv",
        )
    with dl_col2:
        st.download_button(
            label="Download Conflict Report",
            data=conflicts_df.to_csv(index=False).encode("utf-8"),
            file_name="scheduling_conflicts_report.csv",
            mime="text/csv",
        )
    with dl_col3:
        st.download_button(
            label="Download Understaffing Report",
            data=understaffed_df.to_csv(index=False).encode("utf-8"),
            file_name="understaffing_report.csv",
            mime="text/csv",
        )


def main() -> None:
    """Initialize SQLite, configure the page layout, and route sidebar navigation."""
    st.set_page_config(
        page_title="Smart Employee Shift Management System",
        page_icon="📅",
        layout="wide",
    )

    st.title("Smart Employee Shift Management System")

    # Initialize SQLite tables and seed sample_data.csv once on first startup.
    try:
        init_database(DEFAULT_DB_PATH, DEFAULT_SEED_CSV)
    except sqlite3.Error as exc:
        logger.error("Database initialization failed (%s).", type(exc).__name__)
        st.error("Unable to initialize the application database. Please contact support.")
        return

    st.sidebar.title("Navigation")
    navigation_options = [
        "Dashboard",
        "Employees",
        "Shifts",
        "Conflicts",
        "Understaffing",
        "Reports",
    ]
    selected_page = st.sidebar.radio("Go to", navigation_options)

    st.sidebar.divider()
    st.sidebar.caption("Phase 7: Security & Validation")

    if selected_page == "Dashboard":
        render_dashboard(DEFAULT_DB_PATH)
    elif selected_page == "Employees":
        render_employees_page(DEFAULT_DB_PATH)
    elif selected_page == "Shifts":
        render_shifts_page(DEFAULT_DB_PATH)
    elif selected_page == "Conflicts":
        render_conflicts_page(DEFAULT_DB_PATH)
    elif selected_page == "Understaffing":
        render_understaffing_page(DEFAULT_DB_PATH)
    else:
        render_reports_page(DEFAULT_DB_PATH)


if __name__ == "__main__":
    main()
