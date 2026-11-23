"""Compact text rows, limits, the "N more" footer and input checks shared by list tools."""

from .announcements import announcement_day, announcement_line
from .attendance import (
    ATTENDANCE_KINDS,
    attendance_day,
    attendance_line,
    attendance_sort_key,
    attendance_summary_line,
)
from .behavior import BEHAVIOR_KINDS, behavior_day, behavior_line
from .calendar import calendar_event, calendar_line, calendar_span
from .common import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    PREVIEW_CHARS,
    SUBJECT_WIDTH,
    ToolInputError,
    clamp_limit,
    cut,
    date_range,
    freshness,
    iso_date,
    pick,
    preview,
    rows,
    section,
    within,
)
from .exams import exam_day, exam_line
from .files import attachment_line, file_line
from .grades import final_grade_line, grade_day, grade_line
from .homework import homework, homework_day, homework_line, homework_sort_key
from .messages import message, message_line
from .timetable import (
    substitution_day,
    substitution_line,
    timetable_day,
    timetable_line,
    timetable_mark,
)

__all__ = [
    "ATTENDANCE_KINDS",
    "BEHAVIOR_KINDS",
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "PREVIEW_CHARS",
    "SUBJECT_WIDTH",
    "ToolInputError",
    "announcement_day",
    "announcement_line",
    "attachment_line",
    "attendance_day",
    "attendance_line",
    "attendance_sort_key",
    "attendance_summary_line",
    "behavior_day",
    "behavior_line",
    "calendar_event",
    "calendar_line",
    "calendar_span",
    "clamp_limit",
    "cut",
    "date_range",
    "exam_day",
    "exam_line",
    "file_line",
    "final_grade_line",
    "freshness",
    "grade_day",
    "grade_line",
    "homework",
    "homework_day",
    "homework_line",
    "homework_sort_key",
    "iso_date",
    "message",
    "message_line",
    "pick",
    "preview",
    "rows",
    "section",
    "substitution_day",
    "substitution_line",
    "timetable_day",
    "timetable_line",
    "timetable_mark",
    "within",
]
