from typing import Annotated

from pydantic import Field

from .. import render
from ..models import BehaviorEntry
from ..service import Cached
from . import core
from .core import READ_ONLY, From, Limit, Refresh, To, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def list_behavior(
    from_: From = None,
    to: To = None,
    kind: Annotated[
        str | None, Field(description="Kind of note (uwaga): positive, negative, neutral, other.")
    ] = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List behavior notes (zachowanie), newest first: date, kind, points when shown, teacher
    and the first 120 characters of the note."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_behavior(from_, to, kind, refresh)
    lines = [render.behavior_line(e) for e in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_behavior(
    from_: str | None, to: str | None, kind: str | None, refresh: bool
) -> Cached[BehaviorEntry]:
    start, end = render.date_range(from_, to)
    entries, fetched_at, stale = core.service().behavior(refresh)
    if kind:
        kind = render.pick(kind, render.BEHAVIOR_KINDS, "kind")
    matching = [
        e
        for e in entries
        if (kind is None or e.kind == kind) and render.within(render.behavior_day(e), start, end)
    ]
    matching.sort(key=lambda e: e.entered_at.isoformat() if e.entered_at else "", reverse=True)
    return matching, fetched_at, stale
