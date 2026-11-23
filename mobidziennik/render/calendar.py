"""Calendar rows."""

from datetime import date, datetime

from ..models import (
    CalendarEvent,
)
from .common import SUBJECT_WIDTH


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
