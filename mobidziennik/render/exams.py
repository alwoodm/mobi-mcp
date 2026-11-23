"""Exam rows."""

from datetime import date, datetime

from ..models import (
    Assessment,
)
from .common import SUBJECT_WIDTH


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
