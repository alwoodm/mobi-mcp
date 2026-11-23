"""Cache-or-fetch per section: the only module that joins client, parsers and store."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, TypeAdapter

from .client import Session
from .config import Settings
from .errors import MobiError
from .models import (
    AttendanceRecord,
    AttendanceSummary,
    ClassificationGrade,
    Grade,
    GradesResponse,
    NamedRef,
    Substitution,
    TimetableEntry,
)
from .parsers.attendance import (
    parse_attendance_summary,
    parse_attendance_week,
    parse_attendance_week_start,
)
from .parsers.grades import parse_final_grades, parse_grade_subjects, parse_grades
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
        ("grades", "attendance", "homework", "exams", "calendar"), timedelta(minutes=30)
    ),
    **dict.fromkeys(("timetable", "context", "files"), timedelta(hours=24)),
}

MAX_ATTENDANCE_WEEKS = 8

type Cached[T] = tuple[list[T], datetime, bool]
# Section models and the names of every subject on the same page.
type WithSubjects[T] = tuple[Cached[T], list[str]]


def _now() -> datetime:
    return datetime.now(UTC)


def _term_params(term: int | None) -> dict[str, str]:
    return {} if term is None else {"semestr": str(term)}


def _once(fetch: Callable[[], str]) -> Callable[[], str]:
    """Fetch at most once; a failure is raised again, not retried."""
    outcome: list[str | Exception] = []

    def call() -> str:
        if not outcome:
            try:
                outcome.append(fetch())
            except Exception as error:
                outcome.append(error)
        if isinstance(outcome[0], Exception):
            raise outcome[0]
        return outcome[0]

    return call


class NoSuchWeek(MobiError):
    """The school offers no timetable week for the requested day."""


class Service:
    def __init__(
        self, session: Session, store: Store, clock: Callable[[], datetime] = _now
    ) -> None:
        self._session = session
        self._store = store
        self._clock = clock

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
    return Service(Session(settings), Store(settings.data_dir / "mobi.sqlite"))


def get_grades(origin: str, username: str, password: str) -> GradesResponse:
    """Fetch current grades; owns and closes its in-memory HTTP session."""
    with Session(Settings(base_url=origin, login=username, password=password)) as session:
        grades = parse_grades(session.get("/mobile/oceny"))
    return GradesResponse(source=origin, observed_at=datetime.now(UTC), grades=grades)
