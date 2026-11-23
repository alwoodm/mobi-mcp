"""Compact text rows, limits, the "N more" footer and input checks shared by list tools."""

from collections.abc import Iterable
from datetime import date, datetime

from mcp.server.mcpserver.exceptions import ToolError

from .models import ClassificationGrade, Grade

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class ToolInputError(ToolError):
    """A bad tool argument; the message says what to change and reaches the model."""


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    if limit < 1:
        raise ToolInputError(f"limit must be at least 1, got {limit}. Omit it for {DEFAULT_LIMIT}.")
    return min(limit, MAX_LIMIT)


def rows(lines: list[str], total: int, limit: int, fetched_at: datetime, stale: bool) -> str:
    """The first `limit` lines, a footer when `total` is larger, then the freshness line."""
    shown = lines[:limit]
    body = shown or ["Nothing matches the filters."]
    if total > len(shown):
        hint = "Narrow the filter." if limit >= MAX_LIMIT else "Narrow the filter or raise limit."
        body.append(f"… {total - len(shown)} more. {hint}")
    as_of = f"as of {fetched_at.astimezone():%Y-%m-%d %H:%M}"
    body.append(f"STALE {as_of}: the school server could not be reached." if stale else as_of)
    return "\n".join(body)


def _iso_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolInputError(
            f'Invalid date "{value}" for {name}. Use the ISO format, for example 2026-11-23.'
        ) from None


def date_range(from_: str | None, to: str | None) -> tuple[date | None, date | None]:
    """Parse inclusive ISO bounds; either may be missing."""
    start = _iso_date(from_, "from_") if from_ else None
    end = _iso_date(to, "to") if to else None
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
