from datetime import timedelta
from typing import Annotated

from pydantic import Field

from .. import render
from ..models import CalendarEvent
from ..service import Cached
from ..service.calendar import CALENDAR_PATH
from . import core
from .core import READ_ONLY, From, Limit, Refresh, To, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def list_calendar(
    from_: From = None,
    to: To = None,
    kind: Annotated[str | None, Field(description="Exact event category (kategoria).")] = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List class calendar events (kalendarz), soonest first: ID, date or range, category, title.
    Without dates the next 14 days are listed. Use get_calendar_event for the details."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_calendar(from_, to, kind, refresh)
    lines = [render.calendar_line(e) for e in matching[:limit]]
    page = core.page(CALENDAR_PATH)
    return render.rows(lines, len(matching), limit, fetched_at, stale, page)


def find_calendar(
    from_: str | None, to: str | None, kind: str | None, refresh: bool
) -> Cached[CalendarEvent]:
    start, end = render.date_range(from_, to)
    if start is None and end is None:
        start = core.service().today()
        end = start + timedelta(days=13)
    events, fetched_at, stale = core.service().calendar(refresh)
    if kind:
        kind = render.pick(kind, [e.kind_raw for e in events if e.kind_raw], "kind")
    # An event that overlaps the range counts, not only one that starts inside it.
    matching = [
        e
        for e in events
        if (kind is None or e.kind_raw == kind)
        and (start is None or render.calendar_span(e)[1] >= start)
        and (end is None or render.calendar_span(e)[0] <= end)
    ]
    matching.sort(key=render.calendar_span)
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_calendar_event(
    id: Annotated[str, Field(description="Event ID from list_calendar.")],
    refresh: Refresh = False,
) -> str:
    """Show one calendar event (wydarzenie z kalendarza) with its full detail text."""
    (event, *_), fetched_at, stale = core.service().calendar_event(id, refresh)
    lines = [*render.calendar_event(event), core.page(CALENDAR_PATH)]
    return "\n".join([*lines, render.freshness(fetched_at, stale)])
