"""Compact text rows, limits, the "N more" footer and input checks shared by list tools."""

from collections.abc import Iterable
from datetime import date, datetime
from typing import get_args

from mcp.server.mcpserver.exceptions import ToolError

from .models import (
    AttendanceRecord,
    AttendanceStatus,
    AttendanceSummary,
    ClassificationGrade,
    Grade,
    Message,
    MessageSummary,
    Substitution,
    TimetableEntry,
)

# The statuses the model knows, for the get_attendance filter.
ATTENDANCE_KINDS: tuple[str, ...] = get_args(AttendanceStatus.model_fields["kind"].annotation)
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class ToolInputError(ToolError):
    """A bad tool argument; the message says what to change and reaches the model."""


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    if limit < 1:
        raise ToolInputError(f"limit must be at least 1, got {limit}. Omit it for {DEFAULT_LIMIT}.")
    return min(limit, MAX_LIMIT)


def rows(
    lines: list[str],
    total: int,
    limit: int,
    fetched_at: datetime,
    stale: bool,
    note: str | None = None,
) -> str:
    """The first `limit` lines, a footer when `total` is larger, the `note`, the freshness line."""
    shown = lines[:limit]
    body = shown or ["Nothing matches the filters."]
    if total > len(shown):
        hint = "Narrow the filter." if limit >= MAX_LIMIT else "Narrow the filter or raise limit."
        body.append(f"… {total - len(shown)} more. {hint}")
    if note:
        body.append(note)
    body.append(freshness(fetched_at, stale))
    return "\n".join(body)


def freshness(fetched_at: datetime, stale: bool) -> str:
    as_of = f"as of {fetched_at.astimezone():%Y-%m-%d %H:%M}"
    return f"STALE {as_of}: the school server could not be reached." if stale else as_of


def message(id: str, msg: Message, max_chars: int) -> list[str]:
    """Header, plain body cut at `max_chars`, and one line per attachment ID."""
    body = msg.body_text or ""
    if len(body) > max_chars:
        body = (
            f"{body[:max_chars]}\n… truncated, {len(body) - max_chars} more characters. "
            "Raise max_chars."
        )
    lines = [f"{id} | {msg.subject}", f"From: {msg.sender.name if msg.sender else '-'}"]
    if msg.recipients is not None:
        lines.append("To: " + ", ".join(r.person.name for r in msg.recipients))
    lines += ["", body]
    for file in msg.attachments or []:
        size = f"{file.size_bytes} bytes" if file.size_bytes is not None else "size unknown"
        key = file.source_ref.source_key if file.source_ref else "-"
        lines.append(f"Attachment {key} | {file.filename} | {size}")
    return lines


def iso_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolInputError(
            f'Invalid date "{value}" for {name}. Use the ISO format, for example 2026-11-23.'
        ) from None


def date_range(from_: str | None, to: str | None) -> tuple[date | None, date | None]:
    """Parse inclusive ISO bounds; either may be missing."""
    start = iso_date(from_, "from_") if from_ else None
    end = iso_date(to, "to") if to else None
    if start and end and start > end:
        raise ToolInputError(f"from_ ({start}) is after to ({end}). Swap or widen the dates.")
    return start, end


def within(day: date | None, start: date | None, end: date | None) -> bool:
    """Whether `day` is in the inclusive range; an undated row passes only without bounds."""
    if day is None:
        return start is None and end is None
    return (start is None or day >= start) and (end is None or day <= end)


def pick(value: str, valid: Iterable[str], what: str) -> str:
    """The valid value equal to `value` ignoring case; otherwise an error listing all of them."""
    options = sorted(set(valid))
    for option in options:
        if option.casefold() == value.casefold():
            return option
    raise ToolInputError(f'Unknown {what} "{value}". Use one of: {", ".join(options)}.')


def grade_day(grade: Grade) -> date | None:
    """The lesson date, else the day it was entered."""
    return grade.lesson_date or (grade.entered_at.date() if grade.entered_at else None)


def grade_line(grade: Grade) -> str:
    value = grade.display_value + (" (cancelled)" if grade.is_struck_through else "")
    weight = f"weight {grade.weight.normalize():f}" if grade.weight is not None else "weight -"
    fields = (grade.source_id, grade_day(grade), grade.subject, value, weight, grade.category)
    return " | ".join(str(f or "-") for f in (*fields, grade.teacher))


def final_grade_line(grade: ClassificationGrade) -> str:
    return f"{grade.subject.name} | {grade.kind_raw} | {grade.display_value}"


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
    return f"Summary{name} (whole year): {percentage} | {counts} | of {denominator}"


def timetable_mark(entry: TimetableEntry, substitutions: Iterable[Substitution] = ()) -> str:
    """cancelled, substitution (with the replacement when known) or - for a normal lesson."""
    key = entry.source_ref.source_key if entry.source_ref else None
    for sub in substitutions:
        if key and sub.lesson and sub.lesson.source_key == key:
            who = sub.replacement_teacher.name if sub.replacement_teacher else None
            return f"substitution: {who}" if who else "substitution"
    if entry.status == "cancelled":
        return "cancelled"
    return "substitution" if entry.status_raw == "zastępstwo" else "-"


def timetable_line(entry: TimetableEntry, substitutions: Iterable[Substitution] = ()) -> str:
    start, end = entry.period.start, entry.period.end
    clock = f"{start:%H:%M}-{end:%H:%M}" if isinstance(start, datetime) and end else "-"
    teacher = entry.teacher.name if entry.teacher else "-"
    slot = f"{timetable_day(entry)}|{entry.lesson_number or '-'}"
    fields = (slot, clock, entry.subject.name, teacher, entry.room or "-")
    return " | ".join((*fields, timetable_mark(entry, substitutions)))


def timetable_day(entry: TimetableEntry) -> date:
    start = entry.period.start
    return start.date() if isinstance(start, datetime) else start


SUBJECT_WIDTH = 80


def message_line(message: MessageSummary) -> str:
    key = message.source_ref.source_key if message.source_ref else "-"
    subject = message.subject
    if len(subject) > SUBJECT_WIDTH:
        subject = subject[: SUBJECT_WIDTH - 1] + "…"
    state = {None: "-", True: "read", False: "unread"}[message.is_read]
    files = f"{message.attachment_count} files" if message.attachment_count else "-"
    fields = (key, message.date_raw or "-", message.party or "-", subject, state, files)
    return " | ".join(fields)
