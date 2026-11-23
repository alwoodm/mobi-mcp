"""Grade rows."""

from datetime import date

from ..models import (
    ClassificationGrade,
    Grade,
)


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
