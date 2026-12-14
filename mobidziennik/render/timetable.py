from collections.abc import Iterable
from datetime import date, datetime

from ..models import (
    Substitution,
    TimetableEntry,
)


def timetable_mark(entry: TimetableEntry, substitutions: Iterable[Substitution] = ()) -> str:
    """cancelled, substitution (with the replacement and the planned lesson when known) or -
    for a normal lesson."""
    key = entry.source_ref.source_key if entry.source_ref else None
    for sub in substitutions:
        if key and sub.lesson and sub.lesson.source_key == key:
            who = sub.replacement_teacher.name if sub.replacement_teacher else None
            mark = f"substitution: {who}" if who else "substitution"
            return f"{mark}, instead of {sub.planned_lesson}" if sub.planned_lesson else mark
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
