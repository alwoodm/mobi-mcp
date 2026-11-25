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
    # What the grade is for: the teacher's column title, then the comment when there is one.
    topic = " - ".join(t for t in (grade.description, grade.comment) if t)
    fields = (grade.source_id, grade_day(grade), grade.subject, value, weight, grade.category)
    return " | ".join(str(f or "-") for f in (*fields, topic, grade.teacher))


def final_grade_line(grade: ClassificationGrade) -> str:
    return f"{grade.subject.name} | {grade.kind_raw} | {grade.display_value}"
