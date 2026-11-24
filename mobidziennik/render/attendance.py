"""Attendance rows."""

from datetime import date, datetime
from typing import get_args

from ..models import (
    AttendanceRecord,
    AttendanceStatus,
    AttendanceSummary,
)

ATTENDANCE_KINDS: tuple[str, ...] = get_args(AttendanceStatus.model_fields["kind"].annotation)


def attendance_day(record: AttendanceRecord) -> date:
    return (
        record.lesson.period.start.date()
        if isinstance(record.lesson.period.start, datetime)
        else record.lesson.period.start
    )


def attendance_sort_key(record: AttendanceRecord) -> tuple[date, str]:
    return attendance_day(record), record.lesson.period.start.isoformat()


def attendance_line(record: AttendanceRecord) -> str:
    start = record.lesson.period.start
    key = record.source_ref.source_key if record.source_ref else "-"
    clock = f"{start:%H:%M}" if isinstance(start, datetime) else "-"
    status = record.attendance_status
    return " | ".join((key, clock, record.lesson.subject.name, status.kind, status.label))


_PERIODS = {"Cały rok": "whole year", "I okres": "term 1, I okres", "II okres": "term 2, II okres"}


def attendance_summary_line(summary: AttendanceSummary) -> str:
    """The percentage and counts exactly as the page reports them."""
    name = f" {summary.subject.name}" if summary.subject else ""
    percentage = (
        f"{summary.reported_percentage.normalize():f}%"
        if summary.reported_percentage is not None
        else "-"
    )
    counts = ", ".join(f"{c.status.kind} {c.count}" for c in summary.counts or []) or "-"
    denominator = summary.reported_denominator if summary.reported_denominator is not None else "-"
    period = _PERIODS.get(summary.scope.filter_description or "", summary.scope.filter_description)
    return f"Summary{name} ({period}): {percentage} | {counts} | of {denominator}"
