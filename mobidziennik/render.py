"""Compact text rows, limits, the "N more" footer and input checks shared by list tools."""

from collections.abc import Iterable
from datetime import date, datetime
from typing import get_args

from mcp.server.mcpserver.exceptions import ToolError

from .models import (
    Announcement,
    Assessment,
    Assignment,
    Attachment,
    AttendanceRecord,
    AttendanceStatus,
    AttendanceSummary,
    BehaviorEntry,
    CalendarEvent,
    ClassificationGrade,
    Grade,
    Message,
    MessageSummary,
    Submission,
    Substitution,
    TimetableEntry,
)

# The statuses the model knows, for the get_attendance filter.
ATTENDANCE_KINDS: tuple[str, ...] = get_args(AttendanceStatus.model_fields["kind"].annotation)
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
PREVIEW_CHARS = 120
BEHAVIOR_KINDS: tuple[str, ...] = get_args(BehaviorEntry.model_fields["kind"].annotation)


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
    body = cut(msg.body_text or "", max_chars)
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


def homework_day(task: Assignment) -> date | None:
    if task.due is None:
        return None
    start = task.due.start
    return start.date() if isinstance(start, datetime) else start


def homework_sort_key(task: Assignment, today: date) -> tuple[int, int]:
    """Upcoming tasks by due date ascending, then past ones newest first, undated last."""
    day = homework_day(task)
    if day is None:
        return 2, 0
    return (0, day.toordinal()) if day >= today else (1, -day.toordinal())


def homework_line(task: Assignment) -> str:
    key = task.source_ref.source_key if task.source_ref else "-"
    title = (
        task.title if len(task.title) <= SUBJECT_WIDTH else task.title[: SUBJECT_WIDTH - 1] + "…"
    )
    done = {"tak": "done", "nie": "not done"}.get(task.status_raw or "", "-")
    fields = (
        key,
        homework_day(task) or "-",
        task.subject.name if task.subject else "-",
        title,
        done,
        task.author.name if task.author else "-",
    )
    return " | ".join(str(f) for f in fields)


def cut(body: str, max_chars: int) -> str:
    if len(body) <= max_chars:
        return body
    more = len(body) - max_chars
    return f"{body[:max_chars]}\n… truncated, {more} more characters. Raise max_chars."


def homework(id: str, task: Assignment, answers: list[Submission], max_chars: int) -> list[str]:
    """Header, task text, existing answers and attachment IDs (never links)."""
    done = {"tak": "done", "nie": "not done"}.get(task.status_raw or "", "-")
    facts = (
        homework_day(task) or "-",
        task.subject.name if task.subject else "-",
        done,
        task.author.name if task.author else "-",
    )
    lines = [f"{id} | {task.title}", " | ".join(str(f) for f in facts)]
    if task.content_incomplete:
        lines.append(
            "Part of this text sits in an embedded frame that the saved page does not "
            "contain; it is missing here."
        )
    lines += ["", cut(task.description or "-", max_chars)]
    for number, answer in enumerate(answers, 1):
        sent = (
            answer.submitted_at.astimezone().strftime("%Y-%m-%d %H:%M")
            if answer.submitted_at
            else "-"
        )
        lines += ["", f"Answer {number} | {sent}", cut(answer.body_text or "-", max_chars)]
    for file in [*(task.attachments or []), *(f for a in answers for f in a.attachments or [])]:
        size = f"{file.size_bytes} bytes" if file.size_bytes is not None else "size unknown"
        key = file.source_ref.source_key if file.source_ref else "-"
        lines.append(f"Attachment {key} | {file.filename} | {size}")
    return lines


def exam_day(exam: Assessment) -> date:
    start = exam.period.start
    return start.date() if isinstance(start, datetime) else start


def exam_line(exam: Assessment) -> str:
    start = exam.period.start
    clock = f"{start:%H:%M}" if isinstance(start, datetime) else "-"
    topic = exam.description or "-"
    if len(topic) > SUBJECT_WIDTH:
        topic = topic[: SUBJECT_WIDTH - 1] + "…"
    fields = (
        exam_day(exam),
        clock,
        exam.subject.name if exam.subject else "-",
        exam.kind_raw,
        topic,
        exam.author.name if exam.author else "-",
    )
    return " | ".join(str(f) for f in fields)


def calendar_span(event: CalendarEvent) -> tuple[date, date]:
    start, end = event.period.start, event.period.end
    first = start.date() if isinstance(start, datetime) else start
    last = end.date() if isinstance(end, datetime) else end
    return first, last or first


def calendar_line(event: CalendarEvent) -> str:
    first, last = calendar_span(event)
    title = event.title
    if len(title) > SUBJECT_WIDTH:
        title = title[: SUBJECT_WIDTH - 1] + "…"
    fields = (
        event.source_ref.source_key if event.source_ref else "-",
        first if first == last else f"{first}..{last}",
        event.kind_raw or "-",
        title,
    )
    return " | ".join(str(f) for f in fields)


def calendar_event(event: CalendarEvent) -> list[str]:
    return [calendar_line(event), event.description or "-"]


def _preview(value: str | None) -> str:
    """The first PREVIEW_CHARS characters on one line; "-" when empty."""
    if not value:
        return "-"
    value = " ".join(value.split())
    return value if len(value) <= PREVIEW_CHARS else value[: PREVIEW_CHARS - 1] + "…"


def announcement_day(item: Announcement) -> date | None:
    return item.published_at.date() if item.published_at else None


def announcement_line(item: Announcement) -> str:
    fields = (
        announcement_day(item) or "-",
        item.author.name if item.author else "-",
        item.title,
        _preview(item.body_text),
    )
    return " | ".join(str(f) for f in fields)


def behavior_day(entry: BehaviorEntry) -> date | None:
    return entry.entered_at.date() if entry.entered_at else None


def behavior_line(entry: BehaviorEntry) -> str:
    points = f"{entry.points.normalize():f}" if entry.points is not None else "-"
    fields = (
        behavior_day(entry) or "-",
        entry.kind_raw,
        f"points {points}",
        entry.author.name if entry.author else "-",
        _preview(entry.body_text),
    )
    return " | ".join(str(f) for f in fields)


def file_line(id: str, file: Attachment) -> str:
    """ID, name, size and where the file is attached (library, message, homework)."""
    where = id.split(":")[1] if id.count(":") >= 3 else "-"
    size = f"{file.size_bytes} B" if file.size_bytes is not None else "-"
    return " | ".join((id, file.filename, size, where))


def attachment_line(id: str, file: Attachment) -> str:
    """ID, name, size and media type of a downloaded attachment (never its link)."""
    size = f"{file.size_bytes} B" if file.size_bytes is not None else "-"
    return " | ".join((id, file.filename, size, file.media_type or "-"))


def substitution_day(sub: Substitution) -> date | None:
    if sub.period is None:
        return None
    start = sub.period.start
    return start.date() if isinstance(start, datetime) else start


def substitution_line(sub: Substitution) -> str:
    who = " -> ".join(
        n.name for n in (sub.previous_teacher, sub.replacement_teacher) if n is not None
    )
    return " | ".join((str(substitution_day(sub) or "-"), who or "-", sub.description or "-"))


def section(title: str, lines: list[str], list_tool: str, cap: int = 5) -> str:
    """A titled block of at most `cap` rows, then how many more and where to list them."""
    if not lines:
        return f"{title}: none"
    shown = lines[:cap]
    if len(lines) > cap:
        shown.append(f"… {len(lines) - cap} more. Use {list_tool}.")
    return "\n".join([f"{title}:", *shown])
