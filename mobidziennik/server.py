import argparse
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from functools import cache, wraps
from importlib.metadata import version
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import uvicorn
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.auth.provider import ProviderTokenVerifier
from mcp.server.auth.routes import (
    build_resource_metadata_url,
    create_auth_routes,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import Image
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from . import render
from .auth import ApiKeyProvider
from .config import Settings, validate_http_settings
from .errors import MobiError
from .links import file_link, file_route
from .models import (
    Announcement,
    Assessment,
    Assignment,
    Attachment,
    AttendanceRecord,
    AttendanceSummary,
    BehaviorEntry,
    CalendarEvent,
    ClassificationGrade,
    Grade,
    MessageSummary,
    Substitution,
    TimetableEntry,
)
from .service import Cached, NoSuchWeek, Service, open_service

mcp = MCPServer("mobi-mcp")
# Set by http_app: the download link line for a saved file. None over stdio.
link_for: Callable[[Path], str] | None = None
READ_ONLY = ToolAnnotations(read_only_hint=True)

Subject = Annotated[
    str | None, Field(description="Exact subject name (przedmiot), any letter case.")
]
Term = Annotated[
    int | None, Field(ge=1, description="Term number (okres), e.g. 1 or 2. Default: current.")
]
From = Annotated[str | None, Field(description="First day, ISO date, inclusive.")]
To = Annotated[str | None, Field(description="Last day, ISO date, inclusive.")]
Limit = Annotated[int, Field(description="Rows to return, 1 to 100.")]
Refresh = Annotated[bool, Field(description="Fetch from the school even if the store is fresh.")]


@cache
def service() -> Service:
    return open_service(Settings.from_env())


def _school_errors[**P, R](call: Callable[P, R]) -> Callable[P, R]:
    """Turn source errors into tool errors the model can read."""

    @wraps(call)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return call(*args, **kwargs)
        except MobiError as error:
            raise ToolError(str(error)) from None

    return wrapper


DISCLAIMER = (
    "Unofficial: not affiliated with WizjaNet. Educational; for the user's own account only."
)
SECTIONS = (
    "grades (list_grades)",
    "attendance (get_attendance)",
    "timetable (get_timetable)",
    "messages (list_messages, get_message)",
    "homework (list_homework, get_homework)",
    "exams (list_exams)",
    "calendar (list_calendar, get_calendar_event)",
    "announcements (list_announcements)",
    "behavior (list_behavior)",
    "files (list_files, download_attachment, read_attachment)",
)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def get_context(refresh: Refresh = False) -> str:
    """Show the account context: student, school, current term, subjects (przedmioty),
    teachers (nauczyciele), the sections that have tools, today's date and the disclaimer.
    Call this first: it lists the valid subject names for the filters of the other tools."""
    svc = service()
    today = svc.today()
    lines: list[str] = []
    fetched_at, stale = None, False
    try:
        (info, *_), fetched_at, stale = svc.context(refresh)
        if info.student:
            lines.append(f"Student: {info.student}")
        lines += [f"{k}: {v}" for k, v in (("School", info.school), ("Term", info.term)) if v]
    except MobiError as error:
        lines.append(f"Student: unavailable ({error})")
        fetched_at = None
    lines += [f"Today: {today} (Europe/Warsaw)", f"Server: mobi-mcp {version('mobi-mcp')}"]
    teachers: set[str] = set()
    try:
        (grades, _, _), subjects = svc.grades(None, refresh)
        teachers |= {g.teacher for g in grades if g.teacher}
        lines.append("Subjects: " + ", ".join(subjects))
    except MobiError as error:
        lines.append(f"Subjects: unavailable ({error})")
    try:
        entries, _, _ = svc.timetable_week(today, refresh)
        teachers |= {e.teacher.name for e in entries if e.teacher}
    except MobiError:
        pass  # the grades already name most teachers; the timetable only adds some
    if teachers:
        lines.append("Teachers: " + ", ".join(sorted(teachers)))
    lines += ["Sections: " + "; ".join(SECTIONS), DISCLAIMER]
    if fetched_at:
        lines.append(render.freshness(fetched_at, stale))
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    svc = service()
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


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def list_grades(
    subject: Subject = None,
    term: Term = None,
    from_: From = None,
    to: To = None,
    final_only: Annotated[
        bool, Field(description="Only final grades (oceny klasyfikacyjne).")
    ] = False,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List grades (oceny), newest first: ID, date, subject, grade, weight, category, teacher.
    With final_only, list the term's final grades (oceny klasyfikacyjne) instead."""
    limit = render.clamp_limit(limit)
    if final_only:
        finals, fetched_at, stale = find_final_grades(subject, term, from_, to, refresh)
        lines = [render.final_grade_line(g) for g in finals]
        return render.rows(lines, len(lines), limit, fetched_at, stale)
    matching, fetched_at, stale = find_grades(subject, term, from_, to, refresh)
    lines = [render.grade_line(g) for g in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


# The find_* functions hold each tool's filters and order; the REST API (api.py) reuses them.
def find_final_grades(
    subject: str | None, term: int | None, from_: str | None, to: str | None, refresh: bool
) -> Cached[ClassificationGrade]:
    start, end = render.date_range(from_, to)
    if start or end:
        raise render.ToolInputError(
            "Final grades have no date. Remove from_ and to, or set final_only to false."
        )
    (finals, fetched_at, stale), subjects = service().final_grades(term, refresh)
    if subject:
        subject = render.pick(subject, subjects, "subject")
    return [g for g in finals if subject in (None, g.subject.name)], fetched_at, stale


def find_grades(
    subject: str | None, term: int | None, from_: str | None, to: str | None, refresh: bool
) -> Cached[Grade]:
    start, end = render.date_range(from_, to)
    (grades, fetched_at, stale), subjects = service().grades(term, refresh)
    if subject:
        subject = render.pick(subject, subjects, "subject")
    matching = [
        g
        for g in grades
        if subject in (None, g.subject) and render.within(render.grade_day(g), start, end)
    ]
    # Undated grades last; the sort is stable, so ties keep the page order.
    matching.sort(key=lambda g: render.grade_day(g) or date.min, reverse=True)
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    current week, at most 8 weeks."""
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
    today = service().today()
    if status:
        status = render.pick(status, render.ATTENDANCE_KINDS, "status")
    if not (from_ or to):
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    start = start or end or today
    end = end or max(start, today)
    service().attendance_weeks(start, end)
    summaries, _, _ = service().attendance_summary(refresh)
    if subject:
        subject = render.pick(subject, [s.subject.name for s in summaries if s.subject], "subject")
    chosen = [s for s in summaries if (s.subject.name if s.subject else None) == subject]
    chosen.sort(key=lambda s: s.scope.filter_description != "Cały rok")  # whole year first
    records, fetched_at, stale = service().attendance_range(start, end, refresh)
    matching = [
        r
        for r in records
        if subject in (None, r.lesson.subject.name)
        and status in (None, r.attendance_status.kind)
        and render.within(render.attendance_day(r), start, end)
    ]
    matching.sort(key=render.attendance_sort_key, reverse=True)
    return chosen, (matching, fetched_at, stale)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    room and a mark for a cancelled or substituted lesson (zastępstwo). Without arguments:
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
    today = service().today()
    entries, fetched_at, stale = service().timetable_week(first or today, refresh)
    if week:
        shown = entries
    else:
        day = first or today
        shown = [e for e in entries if render.timetable_day(e) == day]
        # The next school day: look ahead at most two more weeks, one fetch per week.
        for weeks in range(1, 3) if not shown and not date else ():
            try:
                entries, fetched_at, stale = service().timetable_week(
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
        subs, sub_fetched, sub_stale = service().substitutions(refresh)
        fetched_at, stale = min(fetched_at, sub_fetched), stale or sub_stale
    shown.sort(key=lambda e: e.period.start.isoformat())
    return (shown, fetched_at, stale), subs


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def list_messages(
    folder: Annotated[str, Field(description="inbox (odebrane) or sent (wysłane).")] = "inbox",
    unread_only: Annotated[bool, Field(description="Only unread messages (inbox only).")] = False,
    sender: Annotated[
        str | None, Field(description="Part of the sender, or of a recipient in sent.")
    ] = None,
    query: Annotated[
        str | None, Field(description="Text in the subject or sender, any letter case.")
    ] = None,
    from_: From = None,
    to: To = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List messages (wiadomości), newest first: ID, date, sender, subject, read state,
    attachments. Never opens a message. Filters search only the newest 10 list pages."""
    limit = render.clamp_limit(limit)
    (matching, fetched_at, stale), note = find_messages(
        folder, unread_only, sender, query, from_, to, limit, refresh
    )
    lines = [render.message_line(m) for m in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale, note)


def find_messages(
    folder: str,
    unread_only: bool,
    sender: str | None,
    query: str | None,
    from_: str | None,
    to: str | None,
    limit: int,
    refresh: bool,
) -> tuple[Cached[MessageSummary], str | None]:
    """The matching messages, newest first, and a note when the search did not see them all."""
    start, end = render.date_range(from_, to)
    folder = render.pick(folder, ("inbox", "sent"), "folder")
    if unread_only and folder == "sent":
        raise render.ToolInputError(
            "Sent messages have no read state. Remove unread_only or use folder inbox."
        )
    svc = service()
    filtered = bool(unread_only or sender or query or start or end)
    pages = svc.MAX_MESSAGE_PAGES if filtered else -(-limit // svc.MESSAGE_PAGE_ROWS)
    (found, fetched_at, stale), capped = svc.messages(folder, pages, refresh)
    matching = [
        m
        for m in found
        if (not unread_only or m.is_read is False)
        and (not sender or sender.casefold() in (m.party or "").casefold())
        and (not query or query.casefold() in f"{m.subject} {m.party or ''}".casefold())
        and render.within(svc.message_day(m), start, end)
    ]
    # A next page was still offered: older messages exist that the search never saw.
    note = (
        f"The search covered only the newest {len(found)} messages."
        if filtered and capped
        else None
    )
    return (matching, fetched_at, stale), note


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def get_message(
    id: Annotated[str, Field(description="Message ID from list_messages.")],
    folder: Annotated[str, Field(description="inbox (odebrane) or sent (wysłane).")] = "inbox",
    max_chars: Annotated[int, Field(ge=1, description="Longest body to return.")] = 6000,
    refresh: Refresh = False,
) -> str:
    """Show one message (wiadomość): sender, recipients (sent only), body and attachment IDs.
    Opening a message marks it as read on the school server."""
    folder = render.pick(folder, ("inbox", "sent"), "folder")
    (message, *_), fetched_at, stale = service().message(id, folder, refresh)
    lines = render.message(id, message, max_chars)
    lines.append(render.freshness(fetched_at, stale))
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def list_homework(
    subject: Subject = None,
    due_from: Annotated[str | None, Field(description="Earliest due date, ISO, inclusive.")] = None,
    due_to: Annotated[str | None, Field(description="Latest due date, ISO, inclusive.")] = None,
    include_archived: Annotated[
        bool, Field(description="Also read the archive (archiwalne), up to 10 pages.")
    ] = False,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List homework (zadania domowe), upcoming first then past newest first: ID, due date,
    subject, title start, done state, teacher. Use get_homework for the full text."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_homework(
        subject, due_from, due_to, include_archived, refresh
    )
    lines = [render.homework_line(t) for t in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_homework(
    subject: str | None,
    due_from: str | None,
    due_to: str | None,
    include_archived: bool,
    refresh: bool,
) -> Cached[Assignment]:
    start, end = render.date_range(due_from, due_to)
    tasks, fetched_at, stale = service().homework(include_archived, refresh)
    if subject:
        try:
            subject = render.pick(subject, [t.subject.name for t in tasks if t.subject], "subject")
        except render.ToolInputError as error:
            if include_archived:
                raise
            raise render.ToolInputError(
                f"{error} Subjects that only have archived tasks need include_archived=True."
            ) from None
    today = service().today()
    matching = [
        t
        for t in tasks
        if (subject is None or (t.subject and t.subject.name == subject))
        and render.within(render.homework_day(t), start, end)
    ]
    matching.sort(key=lambda t: render.homework_sort_key(t, today))
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def get_homework(
    id: Annotated[str, Field(description="Homework ID from list_homework.")],
    max_chars: Annotated[
        int,
        Field(
            ge=1, description="Longest text block; the task text and each answer are cut apiece."
        ),
    ] = 6000,
    refresh: Refresh = False,
) -> str:
    """Show one homework task (zadanie domowe): full text, existing answers and attachment IDs.
    Never sends or changes an answer."""
    (task, *_), answers, fetched_at, stale = service().homework_detail(id, refresh)
    return "\n".join(
        [*render.homework(id, task, answers, max_chars), render.freshness(fetched_at, stale)]
    )


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def list_exams(
    subject: Subject = None,
    from_: From = None,
    to: To = None,
    include_archived: Annotated[
        bool,
        Field(
            description="Also read the archive (archiwalne), up to 10 pages."
            " Past exams also need from_."
        ),
    ] = False,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List tests and quizzes (sprawdziany i kartkówki), soonest first: date, time, subject,
    kind, topic start, teacher. Without dates only today and later are listed."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_exams(subject, from_, to, include_archived, refresh)
    lines = [render.exam_line(e) for e in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_exams(
    subject: str | None, from_: str | None, to: str | None, include_archived: bool, refresh: bool
) -> Cached[Assessment]:
    start, end = render.date_range(from_, to)
    if start is None and end is None:
        start = service().today()
    exams, fetched_at, stale = service().exams(include_archived, refresh)
    if subject:
        try:
            subject = render.pick(subject, [e.subject.name for e in exams if e.subject], "subject")
        except render.ToolInputError as error:
            if include_archived:
                raise
            raise render.ToolInputError(
                f"{error} Subjects that only have archived exams need include_archived=True"
                " and a from_ date."
            ) from None
    matching = [
        e
        for e in exams
        if (subject is None or (e.subject and e.subject.name == subject))
        and render.within(render.exam_day(e), start, end)
    ]
    matching.sort(key=lambda e: e.period.start.isoformat())
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    items, fetched_at, stale = service().announcements(refresh)
    matching = [i for i in items if render.within(render.announcement_day(i), start, end)]
    matching.sort(key=lambda i: render.announcement_day(i) or date.min, reverse=True)
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    entries, fetched_at, stale = service().behavior(refresh)
    if kind:
        kind = render.pick(kind, render.BEHAVIOR_KINDS, "kind")
    matching = [
        e
        for e in entries
        if (kind is None or e.kind == kind) and render.within(render.behavior_day(e), start, end)
    ]
    matching.sort(key=lambda e: e.entered_at.isoformat() if e.entered_at else "", reverse=True)
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_calendar(
    from_: str | None, to: str | None, kind: str | None, refresh: bool
) -> Cached[CalendarEvent]:
    start, end = render.date_range(from_, to)
    if start is None and end is None:
        start = service().today()
        end = start + timedelta(days=13)
    events, fetched_at, stale = service().calendar(refresh)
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
@_school_errors
def get_calendar_event(
    id: Annotated[str, Field(description="Event ID from list_calendar.")],
    refresh: Refresh = False,
) -> str:
    """Show one calendar event (wydarzenie z kalendarza) with its full detail text."""
    (event, *_), fetched_at, stale = service().calendar_event(id, refresh)
    return "\n".join([*render.calendar_event(event), render.freshness(fetched_at, stale)])


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def list_files(
    query: Annotated[
        str | None, Field(description="Text the file name contains, any letter case.")
    ] = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List files (baza plików): the school library plus attachments of messages and homework
    you have already opened, with an ID, name, size and where each is attached."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_files(query, refresh)
    lines = [render.file_line(i, f) for i, f in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_files(query: str | None, refresh: bool) -> Cached[tuple[str, Attachment]]:
    """`att:` ID and file: the attachments opened so far, then the library in page order."""
    (library, fetched_at, stale), opened = service().files(refresh)
    needle = (query or "").casefold()
    matching = [(i, f) for i, f in [*opened.items(), *library] if needle in f.filename.casefold()]
    return matching, fetched_at, stale


AttachmentId = Annotated[
    str, Field(description="Attachment ID (att:…) from get_message, get_homework or list_files.")
]


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def download_attachment(id: AttachmentId) -> str:
    """Download one attachment (załącznik) and return its size, content type and where to get
    it: over HTTP a download link that works without sign-in for 7 days (give it to the user,
    or fetch it yourself), over stdio the local path. A file downloaded before is reused."""
    path, file = service().attachment_bytes(id)
    where = link_for(path) if link_for else f"Saved to {path.resolve()}"
    return f"{render.attachment_line(id, file)}\n{where}"


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
def read_attachment(
    id: AttachmentId,
    max_chars: Annotated[int, Field(ge=1, description="Longest text to return.")] = 8000,
) -> str | list[str | Image]:
    """Read one attachment (załącznik): the text of a PDF, DOCX, plain text, CSV or Markdown
    file, or the image itself for PNG, JPEG, GIF and WebP up to 5 MB. Other types return
    metadata only."""
    _, file, content = service().attachment_content(id)
    header = render.attachment_line(id, file)
    if isinstance(content, bytes):
        return [header, Image(data=content, format=(file.media_type or "").split("/")[-1])]
    if content is None:
        return f"{header}\nThis file cannot be shown here. Use download_attachment to get it."
    if not content.strip():
        scan = file.media_type == "application/pdf"
        return f"{header}\n" + (
            "The PDF has no text layer; it is probably a scan (skan). No OCR is done here."
            if scan
            else "The file has no text."
        )
    return f"{header}\n{render.cut(content, max_chars)}"


def http_app(
    api_key: str,
    public_url: str,
    db: Path | str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    files_dir: Path | None = None,
) -> Starlette:
    """Streamable HTTP behind the SDK's OAuth endpoints; every /mcp and /api/v1 request needs
    a token."""
    from .api import api  # here, not at the top: api.py imports this module

    validate_http_settings(api_key, public_url)
    provider = ApiKeyProvider(api_key, public_url, db, clock)
    # AuthSettings keeps a path-less issuer without a trailing slash; clients compare it exactly.
    urls = AuthSettings.model_validate(
        {
            "issuer_url": public_url,
            "resource_server_url": f"{public_url}/mcp",
            "validate_token_resource": False,  # this server issues tokens only for itself
        }
    )
    issuer, resource = urls.issuer_url, urls.resource_server_url
    assert resource is not None
    local = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    inner = mcp.streamable_http_app(
        # The tunnel forwards the public Host header; claude.ai may send its Origin.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[*local, urlsplit(public_url).netloc],
            allowed_origins=[*(f"http://{h}" for h in local), public_url, "https://claude.ai"],
        )
    )
    metadata = build_resource_metadata_url(resource)
    routes = [
        *create_auth_routes(
            provider,
            issuer,
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        ),
        *create_protected_resource_routes(resource_url=resource, authorization_servers=[issuer]),
        Route("/health", health),
        Route("/login", provider.login, methods=["GET", "POST"]),
        Route("/mcp", RequireAuthMiddleware(inner, [], metadata)),
        Mount("/api/v1", RequireAuthMiddleware(api, [], metadata)),
    ]
    if files_dir is not None:
        folder = files_dir

        def link_line(path: Path) -> str:
            url, until = file_link(public_url, api_key, path.name, clock())
            return (
                f"Download link, no sign-in needed, valid until {until:%Y-%m-%d %H:%M} UTC: {url}"
            )

        global link_for  # noqa: PLW0603 - set once, when the HTTP app is built
        link_for = link_line
        # No token on this route: the signature in the link is the permission.
        routes.append(Route("/files/{name}", file_route(api_key, folder, clock)))
    backend = BearerAuthBackend(ProviderTokenVerifier(provider))

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        try:
            async with inner.router.lifespan_context(app):  # bound to `inner`'s session manager
                yield
        finally:
            provider.store.close()

    return Starlette(
        routes=routes,
        middleware=[
            Middleware(AuthenticationMiddleware, backend=backend),
            Middleware(AuthContextMiddleware),
        ],
        lifespan=lifespan,
    )


async def health(_: Request) -> JSONResponse:
    """Unauthenticated liveness probe for Docker: no account data."""
    return JSONResponse({"status": "ok", "version": version("mobi-mcp")})


def main() -> None:
    parser = argparse.ArgumentParser(description="mobiDziennik MCP server (read-only).")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
        return
    try:
        settings = Settings.from_env()
        api_key, public_url = settings.api_key or "", (settings.public_url or "").rstrip("/")
        validate_http_settings(api_key, public_url)  # before the store creates any file
    except MobiError as error:
        raise SystemExit(str(error)) from None
    app = http_app(
        api_key,
        public_url,
        settings.data_dir / "mobi.sqlite",
        files_dir=settings.data_dir / "files",
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
