"""Cache-or-fetch per section: the only module that joins client, parsers and store."""

import hashlib
import mimetypes
import re
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, TypeAdapter

from .client import Session
from .config import Settings
from .errors import MobiError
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
    GradesResponse,
    Message,
    MessageSummary,
    NamedRef,
    SourceRef,
    Submission,
    Substitution,
    TimetableEntry,
)
from .models.school import ContextInfo
from .normalization import MONTHS
from .parsers.account import parse_account, parse_grade_term
from .parsers.announcements import parse_announcements
from .parsers.attendance import (
    parse_attendance_summary,
    parse_attendance_week,
    parse_attendance_week_start,
)
from .parsers.behavior import parse_behavior
from .parsers.calendar import parse_calendar, parse_calendar_array, parse_calendar_event
from .parsers.documents import docx_text, pdf_text, plain_text
from .parsers.exams import parse_exams
from .parsers.files import parse_file_library
from .parsers.grades import parse_final_grades, parse_grade_subjects, parse_grades
from .parsers.homework import parse_homework_detail, parse_homework_list
from .parsers.messages import parse_message, parse_message_list
from .parsers.timetable import (
    parse_substitutions,
    parse_timetable_week,
    parse_timetable_week_start,
    parse_timetable_weeks,
)
from .store import Store

# Time-to-live per section, as decided in ADR-0002.
TTL = {
    **dict.fromkeys(("messages", "substitutions", "overview"), timedelta(minutes=5)),
    **dict.fromkeys(
        ("grades", "attendance", "homework", "exams", "calendar", "announcements", "behavior"),
        timedelta(minutes=30),
    ),
    **dict.fromkeys(("timetable", "context", "files"), timedelta(hours=24)),
    "message": timedelta.max,  # a fetched body is immutable
}

MAX_ATTENDANCE_WEEKS = 8
# The list pages of each mailbox folder; the pagination links stay inside them.
MESSAGE_PATHS = {"inbox": "/dziennik/wiadomosci/", "sent": "/dziennik/wiadomosciwyslane/"}
# Body pages; only the id is sent. Opening an inbox message marks it as read.
MESSAGE_BODY_PATHS = {"inbox": "/dziennik/wiadodebrana", "sent": "/dziennik/wiadwyslana/"}
# The only query keys a next-page link may carry: sorting and the folder's page number.
# Anything else (kosz=, skasuj, ...) is a write variant of the view and is never sent.
MESSAGE_PAGE_KEYS = {"inbox": "odebrane", "sent": "wyslane"}
MESSAGE_SORT_KEYS = {"sortuj_wg", "sortuj_typ"}
HOMEWORK_PATHS = {
    "current": "/dziennik/zadaniadomowe",
    "archive": "/dziennik/zadaniadomowearchiwalne",
}
EXAM_PATHS = {"current": "/dziennik/sprawdziany", "archive": "/dziennik/sprawdzianyarchiwalne/"}
CALENDAR_PATH = "/dziennik/kalendarz"
CALENDAR_WIDGET_PATH = "/dziennik/kalendarzklasowy"
CALENDAR_DETAIL_PATH = "/dziennik/ajaxkalendarzklasowy"
HOMEWORK_DETAIL_PATH = "/dziennik/wyslijzadanie/"
# Query keys a stored detail link may carry; zmien_status_zrobienia would change the account.
HOMEWORK_DETAIL_KEYS = {"id_zadania", "uczen", "o", "strona"}
MB = 1024 * 1024
MAX_FILE_BYTES = 25 * MB
MAX_IMAGE_BYTES = 5 * MB  # larger images return metadata only
IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
TEXT_TYPES = frozenset({"text/plain", "text/csv", "text/markdown"})
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NOT_A_FILE = (
    "The school sent a web page instead of the file (a login or error page); nothing was "
    "saved. Open the message or task again with refresh=true, then retry."
)
WEEKDAYS = ("pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz.")
_MESSAGE_DAY = re.compile(r"(\w+\.), (\d{1,2}) (\w+),")

type Cached[T] = tuple[list[T], datetime, bool]
# Section models and the names of every subject on the same page.
type WithSubjects[T] = tuple[Cached[T], list[str]]


def _now() -> datetime:
    return datetime.now(UTC)


def _term_params(term: int | None) -> dict[str, str]:
    return {} if term is None else {"semestr": str(term)}


def _once[T](fetch: Callable[[], T]) -> Callable[[], T]:
    """Fetch at most once; a failure is raised again, not retried."""
    outcome: list[T | Exception] = []

    def call() -> T:
        if not outcome:
            try:
                outcome.append(fetch())
            except Exception as error:
                outcome.append(error)
        result = outcome[0]
        if isinstance(result, Exception):
            raise result
        return result

    return call


def safe_name(name: str) -> str:
    """The base name of an untrusted file name, only [A-Za-z0-9._-], never hidden or empty."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)[-120:].lstrip(".") or "file"


class NoSuchWeek(MobiError):
    """The school offers no timetable week for the requested day."""


class Service:
    MESSAGE_PAGE_ROWS = 20  # rows the school shows per list page
    MAX_MESSAGE_PAGES = 10  # hard cap per call
    MAX_HOMEWORK_PAGES = 10  # archive pages per call
    MAX_EXAM_PAGES = 10  # archive pages per call

    def __init__(
        self,
        session: Session,
        store: Store,
        clock: Callable[[], datetime] = _now,
        *,
        files_dir: Path = Path("data") / "files",
    ) -> None:
        self._session = session
        self._store = store
        self._clock = clock
        self._files = files_dir

    def _cached[T: BaseModel](
        self,
        section: str,
        scope: str,
        ttl: timedelta,
        fetch: Callable[[], list[T]],
        model: type[T],
        key: Callable[[T], str],
        *,
        refresh: bool = False,
    ) -> Cached[T]:
        """Models, when they were fetched, and whether they are a stale fallback."""
        # A runtime generic: the section's model class picks the snapshot schema.
        adapter = TypeAdapter[list[T]](list[model])  # pyright: ignore[reportInvalidTypeForm]
        snapshot = self._store.load_snapshot(section, scope)
        now = self._clock()
        if snapshot and not refresh and now - snapshot[1] < ttl:
            return adapter.validate_json(snapshot[0]), snapshot[1], False
        try:
            models = fetch()
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            # A 4xx is an answer about the request, not an outage: never hide it behind a snapshot.
            if isinstance(error, httpx.HTTPStatusError) and error.response.is_client_error:
                raise MobiError(
                    f"The school rejected the {section} request ({scope or 'default'}, "
                    f"HTTP {error.response.status_code}). Change that argument; "
                    "get_context lists the valid values."
                ) from None
            if snapshot is None:
                raise MobiError(
                    "The school server cannot be reached and nothing is stored yet. "
                    "Try again later."
                ) from None
            return adapter.validate_json(snapshot[0]), snapshot[1], True
        self._store.save_snapshot(section, scope, adapter.dump_json(models).decode(), now)
        self._store.upsert_records(section, {key(m): m.model_dump_json() for m in models}, now)
        return models, now, False

    def _grades_page[T: BaseModel](
        self,
        section: str,
        params: dict[str, str],
        parse: Callable[[str], list[T]],
        model: type[T],
        key: Callable[[T], str],
        scope: str,
        refresh: bool,
    ) -> WithSubjects[T]:
        """Models and subject names from one page, cached together from one request."""
        html = _once(lambda: self._session.get("/mobile/oceny", params))
        ttl = TTL["grades"]
        result = self._cached(
            section, scope, ttl, lambda: parse(html()), model, key, refresh=refresh
        )
        subjects, _, _ = self._cached(
            f"{section}_subjects",
            scope,
            ttl,
            lambda: parse_grade_subjects(html()),
            NamedRef,
            lambda s: s.name,
            refresh=refresh,
        )
        return result, [s.name for s in subjects]

    def grades(self, term: int | None = None, refresh: bool = False) -> WithSubjects[Grade]:
        """Partial grades of the current term, or of `term` (okres) when given."""
        return self._grades_page(
            "grades",
            _term_params(term),
            parse_grades,
            Grade,
            lambda g: g.source_id,
            f"term={term or 'current'}",
            refresh,
        )

    def final_grades(
        self, term: int | None = None, refresh: bool = False
    ) -> WithSubjects[ClassificationGrade]:
        """Final grades (oceny klasyfikacyjne); the page gives them no ID."""
        scope = f"term={term or 'current'}"
        return self._grades_page(
            "final_grades",
            {**_term_params(term), "koncowe": "true"},
            parse_final_grades,
            ClassificationGrade,
            lambda g: f"{scope}|{g.subject.name}|{g.kind_raw}",
            scope,
            refresh,
        )

    def context(self, refresh: bool = False) -> Cached[ContextInfo]:
        """Student, school and current term. A page with an unknown layout leaves its part None."""

        def fetch() -> list[ContextInfo]:
            info = ContextInfo()
            parsers: tuple[tuple[str, Callable[[str], ContextInfo]], ...] = (
                ("/mobile/glowna", parse_account),
                ("/mobile/oceny", lambda html: ContextInfo(term=parse_grade_term(html))),
            )
            for path, parse in parsers:
                # A page with an unknown layout only leaves its part out.
                with suppress(MobiError):
                    page = parse(self._session.get(path))
                    info = info.model_copy(update=page.model_dump(exclude_none=True))
            if info == ContextInfo():
                raise MobiError("Neither the start page nor the grades page could be read.")
            return [info]

        return self._cached(
            "context",
            "all",
            TTL["context"],
            fetch,
            ContextInfo,
            lambda _: "context",
            refresh=refresh,
        )

    def overview_since(self, given: datetime | None) -> tuple[datetime, bool]:
        """The cut-off time and whether it is the first run (then first-seen dates mean nothing)."""
        last = self._store.get_meta("overview_last")
        if last is None:
            week_ago = self._clock() - timedelta(days=7)
            return max(given, week_ago) if given else week_ago, True
        return given or datetime.fromisoformat(last), False

    def overview_done(self) -> None:
        self._store.set_meta("overview_last", self._clock().isoformat())

    def grades_first_seen_since(self, since: datetime) -> list[Grade]:
        """Grades the store saw for the first time after `since`, newest first."""
        found = self._store.records_first_seen_since("grades", since)
        return [Grade.model_validate_json(p) for p in reversed(found)]

    def today(self) -> date:
        """Today in the school's time zone."""
        return self._clock().astimezone(ZoneInfo("Europe/Warsaw")).date()

    def attendance_summary(self, refresh: bool = False) -> Cached[AttendanceSummary]:
        """Whole-year attendance percentages and counts (statystyka frekwencji)."""
        return self._cached(
            "attendance_summary",
            "all",
            TTL["attendance"],
            lambda: parse_attendance_summary(self._session.get("/dziennik/statystykafrekwencji")),
            AttendanceSummary,
            lambda s: s.subject.name if s.subject else "all",
            refresh=refresh,
        )

    def attendance_week(self, monday: date, refresh: bool = False) -> Cached[AttendanceRecord]:
        def fetch() -> list[AttendanceRecord]:
            html = self._session.get("/dziennik/frekwencja", {"data_poniedzialek": str(monday)})
            # A valid URL and HTTP 200 do not prove the week: check the selected option.
            shown = parse_attendance_week_start(html)
            if shown != monday:
                raise MobiError(
                    f"The school returned the week of {shown} instead of {monday}. "
                    "Try again with refresh."
                )
            return parse_attendance_week(html)

        return self._cached(
            "attendance",
            f"week={monday}",
            TTL["attendance"],
            fetch,
            AttendanceRecord,
            # The page has no record ID: the parser builds date|lesson number.
            lambda r: r.source_ref.source_key if r.source_ref else "",
            refresh=refresh,
        )

    def timetable_week(self, day: date, refresh: bool = False) -> Cached[TimetableEntry]:
        """The basic plan (plan lekcji) of the week holding `day`, with the school's marks."""
        default: list[str] = []  # the options page, kept when this call fetched it
        first = _once(
            lambda: (
                default.append(self._session.get("/dziennik/planlekcji", {"typ": "podstawowy"}))
                or default[0]
            )
        )
        weeks, _, _ = self._cached(
            "timetable_weeks",
            "podstawowy",
            TTL["timetable"],
            # tydzien values come from the page's own options, never from guessing.
            lambda: [NamedRef(name=str(w)) for w in parse_timetable_weeks(first())],
            NamedRef,
            lambda w: w.name,
            refresh=refresh,
        )
        mondays = [date.fromisoformat(w.name) for w in weeks]
        monday = next((m for m in mondays if m <= day <= m + timedelta(days=6)), None)
        if monday is None:
            raise NoSuchWeek(
                f"The school offers no timetable week containing {day}; choose a date "
                f"from {mondays[0]} to {mondays[-1] + timedelta(days=6)}."
            )

        def fetch() -> list[TimetableEntry]:
            if default and parse_timetable_week_start(default[0]) == monday:
                return parse_timetable_week(default[0])  # the default page is already that week
            html = self._session.get(
                "/dziennik/planlekcji", {"typ": "podstawowy", "tydzien": str(monday)}
            )
            shown = parse_timetable_week_start(html)
            if shown != monday:
                raise MobiError(
                    f"The school returned the week of {shown} instead of {monday}. "
                    "Try again with refresh."
                )
            return parse_timetable_week(html)

        return self._cached(
            "timetable",
            f"week={monday}",
            TTL["timetable"],
            fetch,
            TimetableEntry,
            lambda e: e.source_ref.source_key if e.source_ref else "",
            refresh=refresh,
        )

    def substitutions(self, refresh: bool = False) -> Cached[Substitution]:
        """Substitutions (zastępstwa) the school lists now. Never toggles the page switches."""
        return self._cached(
            "substitutions",
            "all",
            TTL["substitutions"],
            lambda: parse_substitutions(self._session.get("/dziennik/zastepstwa")),
            Substitution,
            lambda s: s.source_ref.source_key if s.source_ref else "",
            refresh=refresh,
        )

    def message_day(self, message: MessageSummary) -> date | None:
        """The list shows no year: take the latest one whose weekday matches the abbreviation."""
        match = _MESSAGE_DAY.search(message.date_raw or "")
        if not match or match[1] not in WEEKDAYS or match[3] not in MONTHS:
            return None
        today = self.today()
        for year in range(today.year, today.year - 8, -1):
            try:
                day = date(year, MONTHS[match[3]], int(match[2]))
            except ValueError:
                continue
            if day <= today and WEEKDAYS[day.weekday()] == match[1]:
                return day
        return None

    def messages(
        self, folder: str, pages: int, refresh: bool = False
    ) -> tuple[Cached[MessageSummary], bool]:
        """The newest messages (wiadomości) of `folder`, `pages` list pages at most.

        Also whether a next page was still offered after the last one fetched.
        Follows the page's own next link; never opens a message.
        """
        pages = min(pages, self.MAX_MESSAGE_PAGES)
        base = MESSAGE_PATHS[folder]
        page_key = MESSAGE_PAGE_KEYS[folder]

        def crawl() -> tuple[list[MessageSummary], bool]:
            found: list[MessageSummary] = []
            path, params, page = base, {}, 1
            for _ in range(pages):
                rows, href = parse_message_list(self._session.get(path, params))
                found += rows
                if href is None:
                    return found, False
                params, page = self._next_message_page(href, base, page_key, page)
            return found, True

        crawled = _once(crawl)
        result = self._cached(
            "messages",
            f"folder={folder};pages={pages}",
            TTL["messages"],
            lambda: crawled()[0],
            MessageSummary,
            # Inbox and sent IDs are separate number spaces: scope them by folder.
            lambda m: f"{folder}|{m.source_ref.source_key}" if m.source_ref else "",
            refresh=refresh,
        )
        # One crawl feeds both snapshots; the empty list means "nothing was left out".
        left_out, _, _ = self._cached(
            "messages_capped",
            f"folder={folder};pages={pages}",
            TTL["messages"],
            lambda: [NamedRef(name="capped")] if crawled()[1] else [],
            NamedRef,
            lambda n: n.name,
            refresh=refresh,
        )
        return result, bool(left_out)

    def message(self, id: str, folder: str, refresh: bool = False) -> Cached[Message]:
        """One message with its body (treść); registers its attachments as `att:` IDs."""
        not_found = MobiError(
            f"No {folder} message {id!r}. Use list_messages to find a valid ID and folder."
        )
        if not id.isascii() or not id.isdigit():
            raise not_found

        def fetch() -> list[Message]:
            try:
                message = parse_message(self._session.get(MESSAGE_BODY_PATHS[folder], {"id": id}))
            except httpx.HTTPStatusError as error:
                if error.response.is_client_error:
                    raise not_found from None
                raise
            files = message.attachments or []
            owner = f"{folder}-{id}"
            self.register_attachments("message", owner, files)
            # The cached message keeps the ID, never the link: the attachments section owns links.
            message.attachments = [
                f.model_copy(
                    update={
                        "source_ref": SourceRef(
                            origin="mobidziennik",
                            namespace="attachment_id",
                            scope_key="message",
                            source_key=f"att:message:{owner}:{n}",
                        )
                    }
                )
                for n, f in enumerate(files)
            ]
            return [message]

        result = self._cached(
            "message",
            f"folder={folder};id={id}",
            TTL["message"],
            fetch,
            Message,
            lambda _: f"{folder}|{id}",
            refresh=refresh,
        )
        return result

    def homework(self, include_archived: bool, refresh: bool = False) -> Cached[Assignment]:
        """Current tasks (zadania domowe), plus the archive when asked; archive pages are capped."""

        def crawl() -> list[Assignment]:
            found: list[Assignment] = []
            for kind in ("current", "archive") if include_archived else ("current",):
                base = HOMEWORK_PATHS[kind]
                params: dict[str, str] = {}
                page = 1
                for _ in range(self.MAX_HOMEWORK_PAGES):
                    rows, href = parse_homework_list(self._session.get(base, params))
                    found += rows
                    if href is None:
                        break
                    params, page = self._next_page(href, base, page, "homework")
            return found

        return self._cached(
            "homework",
            f"archived={include_archived}",
            TTL["homework"],
            crawl,
            Assignment,
            lambda a: a.source_ref.source_key if a.source_ref else "",
            refresh=refresh,
        )

    def exams(self, include_archived: bool, refresh: bool = False) -> Cached[Assessment]:
        """Upcoming tests and quizzes (sprawdziany), plus the archive when asked; capped pages."""

        def crawl() -> list[Assessment]:
            found: list[Assessment] = []
            for kind in ("current", "archive") if include_archived else ("current",):
                base = EXAM_PATHS[kind]
                params: dict[str, str] = {}
                page = 1
                for _ in range(self.MAX_EXAM_PAGES):
                    rows, href = parse_exams(self._session.get(base, params))
                    found += rows
                    if href is None:
                        break
                    params, page = self._next_page(href, base, page, "exam")
            return found

        return self._cached(
            "exams",
            f"archived={include_archived}",
            TTL["exams"],
            crawl,
            Assessment,
            # The page has no ID: start, subject and kind are stable and unique enough.
            lambda e: "|".join(
                (e.period.start.isoformat(), e.subject.name if e.subject else "-", e.kind_raw)
            ),
            refresh=refresh,
        )

    def announcements(self, refresh: bool = False) -> Cached[Announcement]:
        """School announcements (komunikaty)."""
        return self._cached(
            "announcements",
            "",
            TTL["announcements"],
            lambda: parse_announcements(self._session.get("/dziennik/komunikaty", {})),
            Announcement,
            # The page has no ID: title and text together identify an announcement.
            lambda a: f"{a.title}|{a.body_text}",
            refresh=refresh,
        )

    def behavior(self, refresh: bool = False) -> Cached[BehaviorEntry]:
        """Behavior notes (zachowanie)."""
        return self._cached(
            "behavior",
            "",
            TTL["behavior"],
            lambda: parse_behavior(self._session.get("/dziennik/zachowanie", {})),
            BehaviorEntry,
            # The page has no ID: time, kind and text identify a note.
            lambda b: f"{b.entered_at}|{b.kind_raw}|{b.body_text}",
            refresh=refresh,
        )

    def calendar(self, refresh: bool = False) -> Cached[CalendarEvent]:
        """Class calendar events (kalendarz) as the list page gives them."""
        return self._cached(
            "calendar",
            "",
            TTL["calendar"],
            self._fetch_calendar,
            CalendarEvent,
            # Synthetic entries (holidays) have no ID: start and title identify them.
            lambda e: e.source_ref.source_key if e.source_ref else f"{e.period.start}|{e.title}",
            refresh=refresh,
        )

    def _fetch_calendar(self) -> list[CalendarEvent]:
        events = parse_calendar(self._session.get(CALENDAR_PATH))
        # Only the widget page carries the array with the detail form fields (typ, uczen).
        widget = parse_calendar_array(self._session.get(CALENDAR_WIDGET_PATH)) or []
        forms = {e.source_ref.source_key: e.detail_form for e in widget if e.source_ref}
        return [
            e.model_copy(update={"detail_form": forms.get(e.source_ref.source_key)})
            if e.source_ref and e.source_ref.source_key in forms
            else e
            for e in events
        ]

    def calendar_event(self, id: str, refresh: bool = False) -> Cached[CalendarEvent]:
        """One event with its detail text; a form POST, because a GET returns an empty body."""
        payload = self._store.record("calendar", id)
        if payload is None:
            raise MobiError(
                f"No calendar event {id!r} is known. Use list_calendar to find a valid ID."
            )
        listed = CalendarEvent.model_validate_json(payload)
        if listed.detail_form is None:
            raise MobiError(
                f"Calendar event {id!r} has no detail record at the school; "
                "list_calendar already shows everything there is."
            )
        form = listed.detail_form

        def fetch() -> list[CalendarEvent]:
            title, body = parse_calendar_event(self._session.post_form(CALENDAR_DETAIL_PATH, form))
            return [listed.model_copy(update={"title": title, "description": body})]

        return self._cached(
            "calendar_event",
            f"id={id}",
            TTL["calendar"],
            fetch,
            CalendarEvent,
            lambda _: id,
            refresh=refresh,
        )

    @staticmethod
    def _next_page(href: str, base: str, page: int, section: str) -> tuple[dict[str, str], int]:
        link = urlsplit(href)
        query = parse_qsl(link.query, keep_blank_values=True)
        params = dict(query)
        number = params.get("strona", "")
        if (
            link.path.rstrip("/") != base.rstrip("/")
            or len(params) != len(query)
            or not set(params) <= {"uczen", "strona"}
            or not all(v.isascii() and v.isdigit() for v in params.values())
            or not number
            or int(number) <= page
        ):
            raise MobiError(
                f"The {section} page links to an unexpected address ({href}); "
                "the parser needs an update."
            )
        return params, int(number)

    def homework_detail(
        self, id: str, refresh: bool = False
    ) -> tuple[list[Assignment], list[Submission], datetime, bool]:
        """One task with its answers; the request parameters come from the listed row's link."""
        payload = self._store.record("homework", id)
        not_listed = MobiError(
            f"No homework {id!r} is known. Use list_homework (with include_archived for "
            "old tasks) to find a valid ID."
        )
        if payload is None:
            raise not_listed
        link = urlsplit(Assignment.model_validate_json(payload).detail_href or "")
        query = parse_qsl(link.query, keep_blank_values=True)
        params = dict(query)
        if (
            link.path != HOMEWORK_DETAIL_PATH
            or len(params) != len(query)
            or not {"id_zadania", "uczen", "o"} <= set(params)
            or not set(params) <= HOMEWORK_DETAIL_KEYS
            or params["id_zadania"] != id
        ):
            raise not_listed

        def build() -> tuple[list[Assignment], list[Submission]]:
            task, answers = parse_homework_detail(self._session.get(link.path, params))
            files = [*(task.attachments or []), *(f for a in answers for f in a.attachments or [])]
            self.register_attachments("homework", id, files)
            refs = iter(range(len(files)))

            def with_ids(items: list[Attachment]) -> list[Attachment]:
                return [
                    f.model_copy(
                        update={
                            "source_ref": SourceRef(
                                origin="mobidziennik",
                                namespace="attachment_id",
                                scope_key="homework",
                                source_key=f"att:homework:{id}:{next(refs)}",
                            )
                        }
                    )
                    for f in items
                ]

            task.attachments = with_ids(task.attachments or [])
            ref = SourceRef(
                origin="mobidziennik", namespace="homework", scope_key="detail", source_key=id
            )
            for n, answer in enumerate(answers):
                answer.assignment = ref
                answer.attachments = with_ids(answer.attachments or [])
                answer.source_ref = ref.model_copy(update={"source_key": f"{id}|{n}"})
            return [task], answers

        built = _once(build)
        scope = f"id={id}"
        tasks, fetched, stale = self._cached(
            "homework_detail",
            scope,
            TTL["homework"],
            lambda: built()[0],
            Assignment,
            lambda _: id,
            refresh=refresh,
        )
        answers, fetched2, stale2 = self._cached(
            "homework_answers",
            scope,
            TTL["homework"],
            lambda: built()[1],
            Submission,
            lambda a: a.source_ref.source_key if a.source_ref else id,
            refresh=refresh,
        )
        return tasks, answers, min(fetched, fetched2), stale or stale2

    def files(
        self, refresh: bool = False
    ) -> tuple[Cached[tuple[str, Attachment]], dict[str, Attachment]]:
        """The current library (baza plików) as `att:` ID and file, in page order, plus the
        message and homework attachments opened so far."""

        def library_id(file: Attachment) -> str:
            tail = file.source_ref.source_key.rsplit("=", 1)[-1] if file.source_ref else ""
            if not tail.isdigit():
                raise MobiError("The file library has a row without a numeric file ID.")
            return f"att:library:{tail}:0"

        def fetch() -> list[Attachment]:
            files = parse_file_library(self._session.get("/dziennik/bazaplikow", {}))
            for file in files:
                # The row's own ID is the stable key, so each file gets its own owner.
                self.register_attachments("library", library_id(file).split(":")[2], [file])
            return files

        files, fetched_at, stale = self._cached(
            "files", "", TTL["files"], fetch, Attachment, library_id, refresh=refresh
        )
        others = {
            id: Attachment.model_validate_json(payload)
            for id, payload in self._store.records("attachments").items()
            if not id.startswith("att:library:")
        }
        return ([(library_id(f), f) for f in files], fetched_at, stale), others

    def register_attachments(self, section: str, owner: str, files: list[Attachment]) -> None:
        """Store each file's metadata and link under `att:<section>:<owner>:<index>`."""
        self._store.upsert_records(
            "attachments",
            {f"att:{section}:{owner}:{n}": a.model_dump_json() for n, a in enumerate(files)},
            self._clock(),
        )

    def attachment(self, id: str) -> Attachment:
        """The registered attachment `id`; its source_ref holds the relative link."""
        payload = self._store.record("attachments", id)
        if payload is None:
            raise MobiError(
                f"No such attachment {id!r}. Call get_message, get_homework or list_files first; "
                "they list the attachment IDs."
            )
        return Attachment.model_validate_json(payload)

    def _saved_path(self, file: Attachment) -> Path:
        path = self._files / f"{(file.sha256 or '')[:16]}-{safe_name(file.filename)}"
        if path.resolve().parent != self._files.resolve():  # safe_name makes this unreachable
            raise MobiError("The attachment name would leave the files folder; it was refused.")
        return path

    def attachment_bytes(self, id: str) -> tuple[Path, Attachment]:
        """Save attachment `id` under the files folder once; its path and its updated record
        with the exact size, media type and SHA-256."""
        file = self.attachment(id)
        if file.download_status == "downloaded" and file.sha256:
            path = self._saved_path(file)
            if path.is_file():
                return path, file
        if file.source_ref is None:
            raise MobiError(f"Attachment {id!r} has no download link. Open its message again.")
        link = urlsplit(file.source_ref.source_key)
        try:
            data, content_type, name = self._session.get_bytes(
                link.path,
                dict(parse_qsl(link.query, keep_blank_values=True)),
                max_bytes=MAX_FILE_BYTES,
            )
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            # The messages never name the link: it stays inside the server.
            if isinstance(error, httpx.HTTPStatusError) and error.response.is_client_error:
                raise MobiError(
                    f"The school no longer serves attachment {id!r} "
                    f"(HTTP {error.response.status_code}). Open its message, task or list_files "
                    "again with refresh=true, then retry."
                ) from None
            raise MobiError("The school server cannot be reached. Try again later.") from None
        media_type = content_type.split(";")[0].strip().lower()
        head = data.lstrip().removeprefix(b"\xef\xbb\xbf").lstrip()[:15].lower()
        if "html" in media_type or head.startswith((b"<!doctype", b"<html")):
            raise MobiError(NOT_A_FILE)
        filename = name or file.filename
        if media_type in ("", "application/octet-stream"):
            media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        file = file.model_copy(
            update={
                "filename": filename,
                "media_type": media_type,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "download_status": "downloaded",
            }
        )
        path = self._saved_path(file)
        if not path.is_file():
            self._files.mkdir(mode=0o700, parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")  # a crash never leaves a short file
            part.unlink(missing_ok=True)
            part.touch(mode=0o600)
            part.write_bytes(data)
            part.replace(path)
        self._store.upsert_records("attachments", {id: file.model_dump_json()}, self._clock())
        return path, file

    def attachment_content(self, id: str) -> tuple[Path, Attachment, str | bytes | None]:
        """The saved file, its record and what can be shown of it: the text of a PDF, DOCX or
        plain text file, the bytes of an image up to 5 MB, otherwise None."""
        path, file = self.attachment_bytes(id)
        kind = file.media_type or ""
        if kind == "application/pdf":
            return path, file, pdf_text(path.read_bytes())
        if kind == DOCX_TYPE:
            return path, file, docx_text(path.read_bytes())
        if kind in TEXT_TYPES:
            return path, file, plain_text(path.read_bytes())
        if kind in IMAGE_TYPES and (file.size_bytes or 0) <= MAX_IMAGE_BYTES:
            return path, file, path.read_bytes()
        return path, file, None

    @staticmethod
    def _next_message_page(
        href: str, base: str, page_key: str, page: int
    ) -> tuple[dict[str, str], int]:
        """Query of the next list page; only sorting and a higher page number are accepted."""
        link = urlsplit(href)
        query = parse_qsl(link.query, keep_blank_values=True)
        params = dict(query)
        number = params.get(page_key, "")
        if (
            link.path != base
            or len(params) != len(query)
            or not set(params) <= MESSAGE_SORT_KEYS | {page_key}
            or not number.isascii()
            or not number.isdigit()
            or int(number) <= page
        ):
            raise MobiError(
                f"The messages page links to an unexpected address ({href}); "
                "the parser needs an update."
            )
        return params, int(number)

    def attendance_weeks(self, start: date, end: date) -> tuple[date, int]:
        """The Monday of `start`'s week and the week count to `end`; too many weeks is an error."""
        first = start - timedelta(days=start.weekday())
        weeks = (end - first).days // 7 + 1
        if weeks > MAX_ATTENDANCE_WEEKS:
            raise MobiError(
                f"{start} to {end} covers {weeks} weeks, at most {MAX_ATTENDANCE_WEEKS} "
                "are fetched per call. Narrow from_ and to."
            )
        return first, weeks

    def attendance_range(
        self, start: date, end: date, refresh: bool = False
    ) -> Cached[AttendanceRecord]:
        """Records of every week from the one containing `start` to the one containing `end`."""
        first, weeks = self.attendance_weeks(start, end)
        parts = [self.attendance_week(first + timedelta(weeks=n), refresh) for n in range(weeks)]
        return (
            [r for records, _, _ in parts for r in records],
            min(fetched for _, fetched, _ in parts),
            any(stale for _, _, stale in parts),
        )


def open_service(settings: Settings) -> Service:
    """The service for the configured school, with its store under `data_dir`."""
    return Service(
        Session(settings),
        Store(settings.data_dir / "mobi.sqlite"),
        files_dir=settings.data_dir / "files",
    )


def get_grades(origin: str, username: str, password: str) -> GradesResponse:
    """Fetch current grades; owns and closes its in-memory HTTP session."""
    with Session(Settings(base_url=origin, login=username, password=password)) as session:
        grades = parse_grades(session.get("/mobile/oceny"))
    return GradesResponse(source=origin, observed_at=datetime.now(UTC), grades=grades)
