"""Shift conflict detection logic for the Smart Employee Shift Management System."""

from dataclasses import dataclass
from datetime import datetime

import pandas as pd


CONFLICT_COLUMNS = [
    "employee_id",
    "employee_name",
    "shift_date",
    "shift_1_id",
    "shift_2_id",
    "shift_1_time",
    "shift_2_time",
    "overlap_range",
]


@dataclass(frozen=True)
class _ParsedShift:
    """Internal representation of a validated shift row for overlap checks."""

    shift_id: str
    employee_id: str
    employee_name: str
    shift_date: str
    start_min: int
    end_min: int
    start_str: str
    end_str: str


def parse_time_to_minutes(value: object) -> int | None:
    """Convert a time string (HH:MM or HH:MM:SS) to minutes since midnight, or None."""
    if value is None or pd.isna(value):
        return None

    text = str(value).strip()
    if not text:
        return None

    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.hour * 60 + parsed.minute
        except ValueError:
            continue

    return None


def format_minutes(minutes: int) -> str:
    """Format minutes since midnight back into a 24-hour HH:MM string."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _parse_valid_shifts(df: pd.DataFrame) -> list[_ParsedShift]:
    """Extract shift rows with valid employee, date, and start < end times."""
    required = {"shift_id", "employee_id", "shift_date", "start_time", "end_time"}
    if df is None or df.empty or not required.issubset(df.columns):
        return []

    parsed_dates = pd.to_datetime(df["shift_date"], errors="coerce")
    valid_shifts: list[_ParsedShift] = []

    for idx, row in df.iterrows():
        parsed_date = parsed_dates.loc[idx]
        if pd.isna(parsed_date):
            continue

        emp_raw = row.get("employee_id")
        if emp_raw is None or pd.isna(emp_raw):
            continue
        employee_id = str(emp_raw).strip()
        if not employee_id:
            continue

        start_min = parse_time_to_minutes(row.get("start_time"))
        end_min = parse_time_to_minutes(row.get("end_time"))
        # Skip rows with missing/invalid times or non-positive durations.
        if start_min is None or end_min is None or start_min >= end_min:
            continue

        shift_raw = row.get("shift_id")
        shift_id = "" if shift_raw is None or pd.isna(shift_raw) else str(shift_raw).strip()

        name_raw = row.get("employee_name") if "employee_name" in df.columns else ""
        employee_name = "" if name_raw is None or pd.isna(name_raw) else str(name_raw).strip()

        valid_shifts.append(
            _ParsedShift(
                shift_id=shift_id,
                employee_id=employee_id,
                employee_name=employee_name,
                shift_date=parsed_date.strftime("%Y-%m-%d"),
                start_min=start_min,
                end_min=end_min,
                start_str=format_minutes(start_min),
                end_str=format_minutes(end_min),
            )
        )

    return valid_shifts


def detect_conflicts(df: pd.DataFrame) -> pd.DataFrame:
    """Detect overlapping shifts for the same employee on the same date.

    Adjacent shifts (e.g., 09:00-13:00 and 13:00-17:00) are not flagged because
    their overlap length is zero (overlap_start == overlap_end).
    """
    valid_shifts = _parse_valid_shifts(df)
    if not valid_shifts:
        return pd.DataFrame(columns=CONFLICT_COLUMNS)

    # Group shifts by (employee_id, shift_date) so different employees/dates never collide.
    grouped: dict[tuple[str, str], list[_ParsedShift]] = {}
    for shift in valid_shifts:
        key = (shift.employee_id, shift.shift_date)
        grouped.setdefault(key, []).append(shift)

    conflicts: list[dict[str, str]] = []
    for (employee_id, shift_date), shifts in sorted(grouped.items()):
        shifts.sort(key=lambda s: (s.start_min, s.end_min, s.shift_id))

        for i, first in enumerate(shifts):
            for second in shifts[i + 1 :]:
                # Because shifts are sorted by start_min, no later shift can overlap `first`.
                if second.start_min >= first.end_min:
                    break

                overlap_start = max(first.start_min, second.start_min)
                overlap_end = min(first.end_min, second.end_min)
                if overlap_start < overlap_end:
                    conflicts.append(
                        {
                            "employee_id": employee_id,
                            "employee_name": first.employee_name or second.employee_name,
                            "shift_date": shift_date,
                            "shift_1_id": first.shift_id,
                            "shift_2_id": second.shift_id,
                            "shift_1_time": f"{first.start_str}–{first.end_str}",
                            "shift_2_time": f"{second.start_str}–{second.end_str}",
                            "overlap_range": (
                                f"{format_minutes(overlap_start)}–{format_minutes(overlap_end)}"
                            ),
                        }
                    )

    if not conflicts:
        return pd.DataFrame(columns=CONFLICT_COLUMNS)

    return pd.DataFrame(conflicts, columns=CONFLICT_COLUMNS)
