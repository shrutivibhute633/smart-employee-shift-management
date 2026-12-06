"""Understaffing detection logic for the Smart Employee Shift Management System."""

from dataclasses import dataclass
from datetime import date

import pandas as pd

from backend.conflict_detector import format_minutes, parse_time_to_minutes


UNDERSTAFFING_COLUMNS = [
    "store_id",
    "shift_date",
    "time_interval",
    "required_employees",
    "actual_employees",
    "shortage_count",
]

EMPLOYEE_REPORT_COLUMNS = [
    "employee_id",
    "employee_name",
    "department",
    "total_shifts",
    "total_hours",
]

STORE_REPORT_COLUMNS = [
    "store_id",
    "total_shifts",
    "unique_employees",
    "total_hours",
    "understaffed_intervals",
    "staffing_summary",
]

# Clearly labelled sample minimum staffing requirements for this practice project.
# Each key maps a store ID (or "default" fallback) to {time_interval: minimum_unique_employees}.
SAMPLE_STAFFING_REQUIREMENTS: dict[str, dict[str, int]] = {
    "default": {
        "06:00-12:00": 2,
        "12:00-18:00": 2,
        "18:00-23:00": 1,
    },
    "STORE-01": {
        "06:00-12:00": 3,
        "12:00-18:00": 3,
        "18:00-23:00": 2,
    },
    "STORE-02": {
        "06:00-12:00": 2,
        "12:00-18:00": 2,
        "18:00-23:00": 2,
    },
    "STORE-03": {
        "06:00-12:00": 2,
        "12:00-18:00": 2,
        "18:00-23:00": 1,
    },
    "STORE-04": {
        "06:00-12:00": 2,
        "12:00-18:00": 2,
        "18:00-23:00": 1,
    },
}


@dataclass(frozen=True)
class _CoverageShift:
    """Validated shift entry used to measure interval staffing coverage."""

    store_id: str
    shift_date: str
    employee_id: str
    start_min: int
    end_min: int


def parse_time_interval(interval_text: str) -> tuple[int, int, str] | None:
    """Parse an interval like '06:00-12:00' or '06:00–12:00' into (start, end, label)."""
    if not isinstance(interval_text, str):
        return None

    normalized = interval_text.replace("–", "-").strip()
    parts = normalized.split("-")
    if len(parts) != 2:
        return None

    start_min = parse_time_to_minutes(parts[0])
    end_min = parse_time_to_minutes(parts[1])
    if start_min is None or end_min is None or start_min >= end_min:
        return None

    label = f"{format_minutes(start_min)}-{format_minutes(end_min)}"
    return start_min, end_min, label


def _parse_coverage_shifts(df: pd.DataFrame) -> list[_CoverageShift]:
    """Extract shift rows with valid store, date, employee, and start < end times."""
    required = {"store_id", "shift_date", "employee_id", "start_time", "end_time"}
    if df is None or df.empty or not required.issubset(df.columns):
        return []

    parsed_dates = pd.to_datetime(df["shift_date"], format="mixed", errors="coerce")
    shifts: list[_CoverageShift] = []

    for idx, row in df.iterrows():
        parsed_date = parsed_dates.loc[idx]
        if pd.isna(parsed_date):
            continue

        store_raw = row.get("store_id")
        emp_raw = row.get("employee_id")
        if store_raw is None or pd.isna(store_raw) or emp_raw is None or pd.isna(emp_raw):
            continue

        store_id = str(store_raw).strip()
        employee_id = str(emp_raw).strip()
        if not store_id or not employee_id:
            continue

        start_min = parse_time_to_minutes(row.get("start_time"))
        end_min = parse_time_to_minutes(row.get("end_time"))
        if start_min is None or end_min is None or start_min >= end_min:
            continue

        shifts.append(
            _CoverageShift(
                store_id=store_id,
                shift_date=parsed_date.strftime("%Y-%m-%d"),
                employee_id=employee_id,
                start_min=start_min,
                end_min=end_min,
            )
        )

    return shifts


def _resolve_store_intervals(
    store_id: str,
    requirements: dict[str, dict[str, int]],
) -> list[tuple[int, int, str, int]]:
    """Return parsed (start_min, end_min, label, required_count) rules for one store."""
    raw_rules = requirements.get(store_id)
    if raw_rules is None:
        raw_rules = requirements.get("default", {})

    resolved: list[tuple[int, int, str, int]] = []
    for interval_key, required_count in raw_rules.items():
        if (
            not isinstance(required_count, int)
            or isinstance(required_count, bool)
            or required_count <= 0
        ):
            continue
        parsed_interval = parse_time_interval(interval_key)
        if parsed_interval is None:
            continue
        start_min, end_min, label = parsed_interval
        resolved.append((start_min, end_min, label, required_count))

    resolved.sort(key=lambda item: (item[0], item[1]))
    return resolved


def detect_understaffing(
    df: pd.DataFrame,
    staffing_requirements: dict[str, dict[str, int]] | None = None,
) -> pd.DataFrame:
    """Detect store/date/time intervals where unique scheduled employees fall short.

    An employee is counted toward an interval if their shift overlaps that interval
    (i.e. max(shift_start, interval_start) < min(shift_end, interval_end)).
    Multiple overlapping shifts for the same employee at the same store and date
    still count as only 1 unique employee.
    """
    requirements = (
        SAMPLE_STAFFING_REQUIREMENTS
        if staffing_requirements is None
        else staffing_requirements
    )
    shifts = _parse_coverage_shifts(df)
    if not shifts or not requirements:
        return pd.DataFrame(columns=UNDERSTAFFING_COLUMNS)

    # Group validated shifts by (store_id, shift_date).
    grouped: dict[tuple[str, str], list[_CoverageShift]] = {}
    for shift in shifts:
        grouped.setdefault((shift.store_id, shift.shift_date), []).append(shift)

    understaffed_rows: list[dict[str, object]] = []
    for (store_id, shift_date), store_shifts in sorted(
        grouped.items(), key=lambda item: (item[0][1], item[0][0])
    ):
        intervals = _resolve_store_intervals(store_id, requirements)
        for interval_start, interval_end, interval_label, required_employees in intervals:
            # Track unique employee IDs rather than raw shift rows.
            covering_employees = {
                shift.employee_id
                for shift in store_shifts
                if max(shift.start_min, interval_start) < min(shift.end_min, interval_end)
            }
            actual_employees = len(covering_employees)
            if actual_employees < required_employees:
                understaffed_rows.append(
                    {
                        "store_id": store_id,
                        "shift_date": shift_date,
                        "time_interval": interval_label,
                        "required_employees": required_employees,
                        "actual_employees": actual_employees,
                        "shortage_count": required_employees - actual_employees,
                    }
                )

    if not understaffed_rows:
        return pd.DataFrame(columns=UNDERSTAFFING_COLUMNS)

    return pd.DataFrame(understaffed_rows, columns=UNDERSTAFFING_COLUMNS)


def calculate_shift_hours(start_time: object, end_time: object) -> float:
    """Calculate shift duration in hours, returning 0.0 for invalid or reversed times."""
    start_min = parse_time_to_minutes(start_time)
    end_min = parse_time_to_minutes(end_time)
    if start_min is None or end_min is None or start_min >= end_min:
        return 0.0
    return round((end_min - start_min) / 60.0, 2)


def _coerce_filter_date(value: date | str | None) -> pd.Timestamp | None:
    """Convert a date or YYYY-MM-DD string into a normalized Timestamp, or NaT on error."""
    if value is None:
        return None
    if isinstance(value, date):
        return pd.Timestamp(value)
    parsed = pd.to_datetime(str(value).strip(), format="%Y-%m-%d", errors="coerce")
    return parsed


def filter_shifts(
    df: pd.DataFrame,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    store_ids: list[str] | None = None,
    employee_ids: list[str] | None = None,
) -> tuple[pd.DataFrame, str | None]:
    """Filter shifts consistently by date range, store IDs, and employee IDs."""
    empty_result = df.iloc[0:0].copy() if df is not None else pd.DataFrame()

    start_ts = _coerce_filter_date(start_date)
    end_ts = _coerce_filter_date(end_date)
    if (start_date is not None and pd.isna(start_ts)) or (
        end_date is not None and pd.isna(end_ts)
    ):
        return empty_result, "Invalid date filter provided. Please select valid dates."

    if start_ts is not None and end_ts is not None and start_ts > end_ts:
        return empty_result, "Start date cannot be later than end date."

    if df is None or df.empty:
        return empty_result, None

    filtered = df.copy()
    if start_ts is not None or end_ts is not None:
        parsed_dates = pd.to_datetime(
            filtered["shift_date"], format="mixed", errors="coerce"
        )
        mask = pd.Series(True, index=filtered.index)
        if start_ts is not None:
            mask &= parsed_dates >= start_ts
        if end_ts is not None:
            mask &= parsed_dates <= end_ts
        filtered = filtered[mask]

    if store_ids:
        filtered = filtered[filtered["store_id"].isin(store_ids)]

    if employee_ids:
        filtered = filtered[filtered["employee_id"].isin(employee_ids)]

    return filtered.reset_index(drop=True), None


def build_employee_report(shifts_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate total assigned shifts and scheduled hours per employee."""
    if shifts_df is None or shifts_df.empty:
        return pd.DataFrame(columns=EMPLOYEE_REPORT_COLUMNS)

    working = shifts_df.copy()
    working["_hours"] = [
        calculate_shift_hours(row.get("start_time"), row.get("end_time"))
        for _, row in working.iterrows()
    ]
    if "department" not in working.columns:
        working["department"] = ""
    if "employee_name" not in working.columns:
        working["employee_name"] = ""

    grouped = (
        working.groupby(["employee_id", "employee_name", "department"], as_index=False)
        .agg(
            total_shifts=("shift_id", "count"),
            total_hours=("_hours", "sum"),
        )
        .sort_values(by=["total_hours", "employee_id"], ascending=[False, True])
        .reset_index(drop=True)
    )
    grouped["total_hours"] = grouped["total_hours"].round(2)
    return grouped[EMPLOYEE_REPORT_COLUMNS]


def build_store_report(
    shifts_df: pd.DataFrame,
    understaffed_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Aggregate shift counts, unique employees, hours, and staffing status per store."""
    if shifts_df is None or shifts_df.empty:
        return pd.DataFrame(columns=STORE_REPORT_COLUMNS)

    working = shifts_df.copy()
    working["_hours"] = [
        calculate_shift_hours(row.get("start_time"), row.get("end_time"))
        for _, row in working.iterrows()
    ]

    grouped = (
        working.groupby("store_id", as_index=False)
        .agg(
            total_shifts=("shift_id", "count"),
            unique_employees=("employee_id", "nunique"),
            total_hours=("_hours", "sum"),
        )
        .sort_values(by="store_id", ascending=True)
        .reset_index(drop=True)
    )
    grouped["total_hours"] = grouped["total_hours"].round(2)

    understaffed_counts: dict[str, tuple[int, int]] = {}
    if understaffed_df is not None and not understaffed_df.empty:
        for store_id, store_rows in understaffed_df.groupby("store_id"):
            understaffed_counts[str(store_id)] = (
                int(len(store_rows)),
                int(store_rows["shortage_count"].sum()),
            )

    interval_counts: list[int] = []
    summaries: list[str] = []
    for _, row in grouped.iterrows():
        store_id = str(row["store_id"])
        intervals, total_shortage = understaffed_counts.get(store_id, (0, 0))
        interval_counts.append(intervals)
        if intervals == 0:
            summaries.append("Adequately staffed")
        else:
            summaries.append(
                f"{intervals} understaffed interval(s) (short {total_shortage})"
            )

    grouped["understaffed_intervals"] = interval_counts
    grouped["staffing_summary"] = summaries
    return grouped[STORE_REPORT_COLUMNS]
