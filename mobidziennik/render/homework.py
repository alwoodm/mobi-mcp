"""Homework rows."""

from datetime import date, datetime

from ..models import (
    Assignment,
    Submission,
)
from .common import SUBJECT_WIDTH, cut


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
