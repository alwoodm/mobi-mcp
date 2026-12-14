from datetime import date
from decimal import Decimal

from ..models import (
    ClassificationGrade,
    Grade,
)


def grade_day(grade: Grade) -> date | None:
    """The lesson date, else the day it was entered."""
    return grade.lesson_date or (grade.entered_at.date() if grade.entered_at else None)


def grade_line(grade: Grade) -> str:
    value = grade.display_value
    # The register's numeric value, when the mark alone does not say it ("5-" is 4.75).
    # Value 0 is how the register stores marks without a value, such as "+" or "np".
    number = f"{grade.numeric_value.normalize():f}" if grade.numeric_value else value
    if number != value:
        value += f" (= {number})"
    if grade.is_struck_through:
        value += " (cancelled)"
    weight = f"weight {grade.weight.normalize():f}" if grade.weight is not None else "weight -"
    if grade.counts_toward_average is False:
        weight += ", not in average"
    # What the grade is for: the teacher's column title, then the comment when there is one.
    topic = " - ".join(t for t in (grade.description, grade.comment) if t)
    fields = (grade.source_id, grade_day(grade), grade.subject, value, weight, grade.category)
    return " | ".join(str(f or "-") for f in (*fields, topic, grade.teacher))


def final_grade_line(grade: ClassificationGrade) -> str:
    return f"{grade.subject.name} | {grade.kind_raw} | {grade.display_value}"


def average_lines(grades: list[Grade]) -> list[str]:
    """Weighted average per subject from the values and weights the register shows;
    cancelled grades, marks without a value and grades the register does not count are left out."""
    sums: dict[str, tuple[Decimal, Decimal, int]] = {}
    for g in grades:
        if (
            not g.numeric_value  # 0 marks a grade without a value ("+", "np")
            or not g.weight
            or g.is_struck_through
            or g.counts_toward_average is False
        ):
            continue
        total, weights, count = sums.get(g.subject, (Decimal(0), Decimal(0), 0))
        sums[g.subject] = (total + g.numeric_value * g.weight, weights + g.weight, count + 1)
    if not sums:
        return []
    parts = [
        f"{subject} {total / weights:.2f} ({count})"
        for subject, (total, weights, count) in sorted(sums.items())
    ]
    # One line keeps the default answer short.
    return ["Weighted averages (grades counted): " + "; ".join(parts)]


def summary_lines(grades: list[Grade]) -> list[str]:
    """One short line per subject: its marks, oldest first. Cancelled grades are left out."""
    marks: dict[str, list[str]] = {}
    for g in sorted(grades, key=lambda g: grade_day(g) or date.min):
        if not g.is_struck_through:
            marks.setdefault(g.subject, []).append(g.display_value)
    return [f"{subject}: {', '.join(values)}" for subject, values in sorted(marks.items())]
