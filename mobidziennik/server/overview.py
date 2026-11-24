from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import Field

from .. import render
from ..errors import MobiError
from . import core
from .core import READ_ONLY, Refresh, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_overview(
    since: Annotated[
        str | None,
        Field(description="ISO date. Default: the previous get_overview call, or 7 days ago."),
    ] = None,
    refresh: Refresh = False,
) -> str:
    """Show what is new (przegląd): grades first seen since the last call, unread messages,
    exams and homework due in 7 days, today's substitutions (zastępstwa). At most 5 rows per
    section. Never opens a message."""
    svc = core.service()
    cut_off = None
    if since:
        day = render.iso_date(since, "since")
        cut_off = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo("Europe/Warsaw"))
    start, first_run = svc.overview_since(cut_off)
    today = svc.today()
    week = today + timedelta(days=7)
    start_day = start.astimezone(ZoneInfo("Europe/Warsaw")).date()
    grades_ok = False
    more_inbox = False

    def new_grades() -> list[str]:
        nonlocal grades_ok
        (grades, _, _), _ = svc.grades(None, refresh)
        if first_run:  # every record is first seen now: use the grades' own dates
            found = [g for g in grades if render.within(render.grade_day(g), start_day, today)]
        else:  # the store also holds other terms' grades: keep the current list's
            current = {g.source_id for g in grades}
            found = [g for g in svc.grades_first_seen_since(start) if g.source_id in current]
        grades_ok = True
        return [render.grade_line(g) for g in found]

    def unread() -> list[str]:
        nonlocal more_inbox
        (found, _, _), more_inbox = svc.messages("inbox", 1, refresh)
        return [render.message_line(m) for m in found if m.is_read is False]

    def exams() -> list[str]:
        found, _, _ = svc.exams(False, refresh)
        due = sorted(
            (e for e in found if render.within(render.exam_day(e), today, week)),
            key=lambda e: e.period.start.isoformat(),
        )
        return [render.exam_line(e) for e in due]

    def homework() -> list[str]:
        found, _, _ = svc.homework(False, refresh)
        due = [
            t
            for t in found
            if render.within(render.homework_day(t), today, week) and render.homework_day(t)
        ]
        due.sort(key=lambda t: render.homework_sort_key(t, today))
        return [render.homework_line(t) for t in due]

    def substitutions() -> list[str]:
        found, _, _ = svc.substitutions(refresh)
        days = sorted(d for s in found if (d := render.substitution_day(s)) and d >= today)
        # Today's, or the next day that has any.
        return [
            render.substitution_line(s)
            for s in found
            if days and render.substitution_day(s) == days[0]
        ]

    shown_since = start.astimezone(ZoneInfo("Europe/Warsaw"))
    lines = [
        f"First run: grades dated since {start_day}, by their own date."
        if first_run
        else f"Since {shown_since:%Y-%m-%d %H:%M}."
    ]
    for title, tool, build in (
        ("New grades", "list_grades", new_grades),
        ("Unread messages", "list_messages with unread_only", unread),
        ("Exams, next 7 days", "list_exams", exams),
        ("Homework due, next 7 days", "list_homework", homework),
        ("Substitutions", "get_timetable", substitutions),
    ):
        try:
            lines.append(render.section(title, build(), tool))
        except MobiError as error:
            lines.append(f"{title}: unavailable ({error})")
    if more_inbox:
        lines.append(
            "Only the newest inbox page was checked for unread messages; "
            "use list_messages with unread_only for the rest."
        )
    if grades_ok:  # else the next call would report every grade as new
        svc.overview_done()
    return "\n".join(lines)
