"""Limits, the "N more" footer, input checks and text helpers shared by every section."""

from collections.abc import Iterable
from datetime import date, datetime

from mcp.server.mcpserver.exceptions import ToolError

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
PREVIEW_CHARS = 120


class ToolInputError(ToolError):
    """A bad tool argument; the message says what to change and reaches the model."""


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    if limit < 1:
        raise ToolInputError(f"limit must be at least 1, got {limit}. Omit it for {DEFAULT_LIMIT}.")
    return min(limit, MAX_LIMIT)


def rows(
    lines: list[str],
    total: int,
    limit: int,
    fetched_at: datetime,
    stale: bool,
    note: str | None = None,
) -> str:
    """The first `limit` lines, a footer when `total` is larger, the `note`, the freshness line."""
    shown = lines[:limit]
    body = shown or ["Nothing matches the filters."]
    if total > len(shown):
        hint = "Narrow the filter." if limit >= MAX_LIMIT else "Narrow the filter or raise limit."
        body.append(f"… {total - len(shown)} more. {hint}")
    if note:
        body.append(note)
    body.append(freshness(fetched_at, stale))
    return "\n".join(body)


def freshness(fetched_at: datetime, stale: bool) -> str:
    as_of = f"as of {fetched_at.astimezone():%Y-%m-%d %H:%M}"
    return f"STALE {as_of}: the school server could not be reached." if stale else as_of


def iso_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolInputError(
            f'Invalid date "{value}" for {name}. Use the ISO format, for example 2026-11-23.'
        ) from None


def date_range(from_: str | None, to: str | None) -> tuple[date | None, date | None]:
    """Parse inclusive ISO bounds; either may be missing."""
    start = iso_date(from_, "from_") if from_ else None
    end = iso_date(to, "to") if to else None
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


SUBJECT_WIDTH = 80


def cut(body: str, max_chars: int) -> str:
    if len(body) <= max_chars:
        return body
    more = len(body) - max_chars
    return f"{body[:max_chars]}\n… truncated, {more} more characters. Raise max_chars."


def preview(value: str | None) -> str:
    """The first PREVIEW_CHARS characters on one line; "-" when empty."""
    if not value:
        return "-"
    value = " ".join(value.split())
    return value if len(value) <= PREVIEW_CHARS else value[: PREVIEW_CHARS - 1] + "…"


def section(title: str, lines: list[str], list_tool: str, cap: int = 5) -> str:
    """A titled block of at most `cap` rows, then how many more and where to list them."""
    if not lines:
        return f"{title}: none"
    shown = lines[:cap]
    if len(lines) > cap:
        shown.append(f"… {len(lines) - cap} more. Use {list_tool}.")
    return "\n".join([f"{title}:", *shown])
