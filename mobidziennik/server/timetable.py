from datetime import timedelta
from typing import Annotated

from pydantic import Field

from .. import render
from ..models import Substitution, TimetableEntry
from ..service import Cached, NoSuchWeek
from . import core
from .core import READ_ONLY, Refresh, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_timetable(
    date: Annotated[
        str | None, Field(description="One day, ISO date. Default: today, or the next school day.")
    ] = None,
    week: Annotated[
        str | None, Field(description="The whole week containing this ISO date.")
    ] = None,
    include_substitutions: Annotated[
        bool, Field(description="Also read the substitutions page (zastępstwa) and mark lessons.")
    ] = True,
    refresh: Refresh = False,
) -> str:
    """Show the timetable (plan lekcji): one row per lesson with number, time, subject, teacher,
    room and a mark for a cancelled or substituted lesson (zastępstwo), with the new teacher
    and the lesson it replaces. Without arguments:
    today, or the next school day when today has no lessons."""
    (shown, fetched_at, stale), subs = find_timetable(date, week, include_substitutions, refresh)
    lines = [render.timetable_line(e, subs) for e in shown]
    return render.rows(lines, len(lines), len(lines), fetched_at, stale)


def find_timetable(
    date: str | None, week: str | None, include_substitutions: bool, refresh: bool
) -> tuple[Cached[TimetableEntry], list[Substitution]]:
    """The lessons in time order and, when asked, the substitutions that may mark them."""
    if date and week:
        raise render.ToolInputError("Give date or week, not both. Remove one of them.")
    given = date or week
    first = render.iso_date(given, "date" if date else "week") if given else None
    today = core.service().today()
    entries, fetched_at, stale = core.service().timetable_week(first or today, refresh)
    if week:
        shown = entries
    else:
        day = first or today
        shown = [e for e in entries if render.timetable_day(e) == day]
        # The next school day: look ahead at most two more weeks, one fetch per week.
        for weeks in range(1, 3) if not shown and not date else ():
            try:
                entries, fetched_at, stale = core.service().timetable_week(
                    today + timedelta(weeks=weeks), False
                )
            except NoSuchWeek:
                break
            later = sorted(e for e in map(render.timetable_day, entries) if e > today)
            if later:
                shown = [e for e in entries if render.timetable_day(e) == later[0]]
                break
    subs: list[Substitution] = []
    if include_substitutions:
        subs, sub_fetched, sub_stale = core.service().substitutions(refresh)
        fetched_at, stale = min(fetched_at, sub_fetched), stale or sub_stale
    shown.sort(key=lambda e: e.period.start.isoformat())
    return (shown, fetched_at, stale), subs
