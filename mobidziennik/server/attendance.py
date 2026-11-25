from datetime import timedelta
from typing import Annotated

from pydantic import Field

from .. import render
from ..models import AttendanceRecord, AttendanceSummary
from ..service import Cached
from . import core
from .core import READ_ONLY, From, Limit, Refresh, Subject, To, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_attendance(
    subject: Subject = None,
    from_: From = None,
    to: To = None,
    status: Annotated[
        str | None,
        Field(description="present, absent, excused, late, exempt or unknown."),
    ] = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """Show attendance (frekwencja): first the summaries the school reports (whole year, then
    each term, okres), then lessons with a status mark, newest first. Without dates: the
    current week, at most 26 weeks."""
    limit = render.clamp_limit(limit)
    chosen, (matching, fetched_at, stale) = find_attendance(subject, from_, to, status, refresh)
    lines = [render.attendance_line(r) for r in matching[:limit]]
    return "".join(render.attendance_summary_line(s) + "\n" for s in chosen) + render.rows(
        lines, len(matching), limit, fetched_at, stale
    )


def find_attendance(
    subject: str | None, from_: str | None, to: str | None, status: str | None, refresh: bool
) -> tuple[list[AttendanceSummary], Cached[AttendanceRecord]]:
    """The subject's summaries, whole year first, and the matching records, newest first."""
    start, end = render.date_range(from_, to)
    today = core.service().today()
    if status:
        status = render.pick(status, render.ATTENDANCE_KINDS, "status")
    if not (from_ or to):
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    start = start or end or today
    end = end or max(start, today)
    core.service().attendance_weeks(start, end)
    summaries, _, _ = core.service().attendance_summary(refresh)
    if subject:
        subject = render.pick(subject, [s.subject.name for s in summaries if s.subject], "subject")
    chosen = [s for s in summaries if (s.subject.name if s.subject else None) == subject]
    chosen.sort(key=lambda s: s.scope.filter_description != "Cały rok")  # whole year first
    records, fetched_at, stale = core.service().attendance_range(start, end, refresh)
    matching = [
        r
        for r in records
        if subject in (None, r.lesson.subject.name)
        and status in (None, r.attendance_status.kind)
        and render.within(render.attendance_day(r), start, end)
    ]
    matching.sort(key=render.attendance_sort_key, reverse=True)
    return chosen, (matching, fetched_at, stale)
