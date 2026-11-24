from datetime import date

from .. import render
from ..models import Announcement
from ..service import Cached
from . import core
from .core import READ_ONLY, From, Limit, Refresh, To, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def list_announcements(
    from_: From = None,
    to: To = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List school announcements (komunikaty), newest first: date, author, title and the first
    120 characters of the text."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_announcements(from_, to, refresh)
    lines = [render.announcement_line(i) for i in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_announcements(from_: str | None, to: str | None, refresh: bool) -> Cached[Announcement]:
    start, end = render.date_range(from_, to)
    items, fetched_at, stale = core.service().announcements(refresh)
    matching = [i for i in items if render.within(render.announcement_day(i), start, end)]
    matching.sort(key=lambda i: render.announcement_day(i) or date.min, reverse=True)
    return matching, fetched_at, stale
