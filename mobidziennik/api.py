from datetime import datetime
from importlib.metadata import version
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import render
from .errors import MobiError, UnknownId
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
    Message,
    MessageSummary,
    Submission,
    Substitution,
    TimetableEntry,
)
from .models.school import ContextInfo
from .server import core
from .server.announcements import find_announcements
from .server.attendance import find_attendance
from .server.behavior import find_behavior
from .server.calendar import find_calendar
from .server.exams import find_exams
from .server.files import find_files
from .server.grades import find_final_grades, find_grades
from .server.homework import find_homework
from .server.messages import find_messages
from .server.timetable import find_timetable
from .service import Cached, NoSuchWeek


class Page[T](BaseModel):
    items: list[T]
    total: int = Field(description="Records that match the filters, before limit.")
    as_of: datetime = Field(description="When the data was fetched from the school.")
    stale: bool = Field(description="True when the school could not be reached.")


class One[T](BaseModel):
    item: T
    as_of: datetime
    stale: bool


class AttendancePage(Page[AttendanceRecord]):
    summaries: list[AttendanceSummary]


class TimetablePage(Page[TimetableEntry]):
    substitutions: list[Substitution]


class MessagePage(Page[MessageSummary]):
    note: str | None = Field(description="Set when the search did not see every message.")


class HomeworkOne(One[Assignment]):
    answers: list[Submission]


class FileItem(BaseModel):
    id: str = Field(description="Attachment ID (att:…).")
    file: Attachment


Subject = Annotated[str | None, Query(description="Exact subject name (przedmiot), any case.")]
Term = Annotated[int | None, Query(ge=1, description="Term number (okres). Default: current.")]
From = Annotated[str | None, Query(alias="from", description="First day, ISO date, inclusive.")]
To = Annotated[str | None, Query(description="Last day, ISO date, inclusive.")]
Limit = Annotated[int, Query(description="Records to return, 1 to 100.")]
Refresh = Annotated[bool, Query(description="Fetch from the school even if the store is fresh.")]
Folder = Annotated[str, Query(description="inbox (odebrane) or sent (wysłane).")]
Archived = Annotated[bool, Query(description="Also read the archive (archiwalne), 10 pages.")]
Kind = Annotated[str | None, Query(description="Exact kind or category, any case.")]
DEFAULT = render.DEFAULT_LIMIT

api = FastAPI(
    title="mobi-mcp REST API",
    version=version("mobi-mcp"),
    description="Read-only JSON over the mobiDziennik service layer. Every request needs "
    "`Authorization: Bearer <MOBI_API_KEY or an issued token>`.",
    redoc_url=None,
)


@api.exception_handler(render.ToolInputError)
async def bad_input(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=400)


@api.exception_handler(NoSuchWeek)
async def bad_week(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=400)


@api.exception_handler(UnknownId)
async def unknown_id(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=404)


@api.exception_handler(MobiError)
async def source_error(_: Request, error: Exception) -> JSONResponse:
    """Unknown layout or unreachable school: never an empty list."""
    return JSONResponse({"detail": str(error)}, status_code=502)


def page[P: Page[Any]](kind: type[P], found: Cached[Any], limit: int, **extra: Any) -> P:
    items, as_of, stale = found
    return kind(items=items[:limit], total=len(items), as_of=as_of, stale=stale, **extra)


@api.get("/context")
def context(refresh: Refresh = False) -> One[ContextInfo]:
    """The student, school and current term."""
    (info, *_), as_of, stale = core.service().context(refresh)
    return One(item=info, as_of=as_of, stale=stale)


@api.get("/grades")
def grades(
    subject: Subject = None,
    term: Term = None,
    from_: From = None,
    to: To = None,
    final_only: Annotated[bool, Query(description="Final grades (klasyfikacyjne).")] = False,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> Page[Grade] | Page[ClassificationGrade]:
    """Grades (oceny), newest first; with final_only, the term's final grades."""
    limit = render.clamp_limit(limit)
    if final_only:
        found = find_final_grades(subject, term, from_, to, refresh)
        return page(Page[ClassificationGrade], found, limit)
    return page(Page[Grade], find_grades(subject, term, from_, to, refresh), limit)


@api.get("/attendance")
def attendance(
    subject: Subject = None,
    from_: From = None,
    to: To = None,
    status: Annotated[
        str | None, Query(description="present, absent, excused, late, exempt or unknown.")
    ] = None,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> AttendancePage:
    """Attendance (frekwencja): the school's summaries and the records, newest first.
    Without dates: the current week, at most 26 weeks."""
    limit = render.clamp_limit(limit)
    chosen, found = find_attendance(subject, from_, to, status, refresh)
    return page(AttendancePage, found, limit, summaries=chosen)


@api.get("/timetable")
def timetable(
    date: Annotated[str | None, Query(description="One day, ISO. Default: today or next.")] = None,
    week: Annotated[str | None, Query(description="The week containing this ISO date.")] = None,
    include_substitutions: Annotated[
        bool, Query(description="Also read the substitutions (zastępstwa).")
    ] = True,
    refresh: Refresh = False,
) -> TimetablePage:
    """Timetable (plan lekcji) in time order, with the substitutions that may mark it."""
    found, subs = find_timetable(date, week, include_substitutions, refresh)
    return page(TimetablePage, found, len(found[0]), substitutions=subs)


@api.get("/messages")
def messages(
    folder: Folder = "inbox",
    unread_only: Annotated[bool, Query(description="Only unread messages (inbox).")] = False,
    sender: Annotated[str | None, Query(description="Part of the sender or recipient.")] = None,
    query: Annotated[str | None, Query(description="Text in the subject or sender.")] = None,
    from_: From = None,
    to: To = None,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> MessagePage:
    """Messages (wiadomości), newest first. Never opens a message. Filters search only the
    newest 10 list pages."""
    limit = render.clamp_limit(limit)
    found, note = find_messages(folder, unread_only, sender, query, from_, to, limit, refresh)
    return page(MessagePage, found, limit, note=note)


@api.get("/messages/{id}")
def message(id: str, folder: Folder = "inbox", refresh: Refresh = False) -> One[Message]:
    """One message (wiadomość) with body, recipients and attachments. Side effect: opening a
    message marks it as read on the school server."""
    folder = render.pick(folder, ("inbox", "sent"), "folder")
    (item, *_), as_of, stale = core.service().message(id, folder, refresh)
    return One(item=item, as_of=as_of, stale=stale)


@api.get("/homework")
def homework(
    subject: Subject = None,
    due_from: Annotated[str | None, Query(description="Earliest due date, ISO.")] = None,
    due_to: Annotated[str | None, Query(description="Latest due date, ISO.")] = None,
    include_archived: Archived = False,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> Page[Assignment]:
    """Homework (zadania domowe), upcoming first, then past newest first."""
    limit = render.clamp_limit(limit)
    found = find_homework(subject, due_from, due_to, include_archived, refresh)
    return page(Page[Assignment], found, limit)


@api.get("/homework/{id}")
def homework_task(id: str, refresh: Refresh = False) -> HomeworkOne:
    """One homework task (zadanie domowe) with its answers. Never sends an answer."""
    (task, *_), answers, as_of, stale = core.service().homework_detail(id, refresh)
    return HomeworkOne(item=task, answers=answers, as_of=as_of, stale=stale)


@api.get("/exams")
def exams(
    subject: Subject = None,
    from_: From = None,
    to: To = None,
    include_archived: Archived = False,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> Page[Assessment]:
    """Tests and quizzes (sprawdziany i kartkówki), soonest first. Without dates: today on."""
    limit = render.clamp_limit(limit)
    found = find_exams(subject, from_, to, include_archived, refresh)
    return page(Page[Assessment], found, limit)


@api.get("/calendar")
def calendar(
    from_: From = None,
    to: To = None,
    kind: Kind = None,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> Page[CalendarEvent]:
    """Class calendar events (kalendarz), soonest first. Without dates: the next 14 days."""
    limit = render.clamp_limit(limit)
    return page(Page[CalendarEvent], find_calendar(from_, to, kind, refresh), limit)


@api.get("/calendar/{id}")
def calendar_event(id: str, refresh: Refresh = False) -> One[CalendarEvent]:
    """One calendar event (wydarzenie z kalendarza) with its detail text."""
    (event, *_), as_of, stale = core.service().calendar_event(id, refresh)
    return One(item=event, as_of=as_of, stale=stale)


@api.get("/announcements")
def announcements(
    from_: From = None, to: To = None, limit: Limit = DEFAULT, refresh: Refresh = False
) -> Page[Announcement]:
    """School announcements (komunikaty), newest first."""
    limit = render.clamp_limit(limit)
    return page(Page[Announcement], find_announcements(from_, to, refresh), limit)


@api.get("/behavior")
def behavior(
    from_: From = None,
    to: To = None,
    kind: Annotated[
        str | None, Query(description="positive, negative, neutral or other (uwaga).")
    ] = None,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> Page[BehaviorEntry]:
    """Behavior notes (zachowanie), newest first."""
    limit = render.clamp_limit(limit)
    return page(Page[BehaviorEntry], find_behavior(from_, to, kind, refresh), limit)


@api.get("/files")
def files(
    query: Annotated[str | None, Query(description="Text in the file name, any case.")] = None,
    limit: Limit = DEFAULT,
    refresh: Refresh = False,
) -> Page[FileItem]:
    """Files (baza plików): opened message and homework attachments, then the library."""
    limit = render.clamp_limit(limit)
    found, as_of, stale = find_files(query, refresh)
    items = [FileItem(id=i, file=f) for i, f in found]
    return page(Page[FileItem], (items, as_of, stale), limit)
