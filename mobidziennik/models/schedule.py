from datetime import date
from typing import Literal

from .common import Entity, NamedRef, Period, SourceRef


class Lesson(Entity):
    subject: NamedRef
    period: Period
    lesson_number: str | None = None
    teacher: NamedRef | None = None
    room: str | None = None
    topic: str | None = None
    status: Literal["planned", "held", "cancelled", "substituted", "unknown"] = "unknown"


class TimetableEntry(Lesson):
    timetable_type: str | None = None
    reference_week: date | None = None


class Substitution(Entity):
    lesson: SourceRef | None = None
    period: Period | None = None
    planned_lesson: str | None = None  # as the page words it: teacher and subject
    previous_teacher: NamedRef | None = None
    replacement_teacher: NamedRef | None = None
    previous_room: str | None = None
    replacement_room: str | None = None
    description: str | None = None
