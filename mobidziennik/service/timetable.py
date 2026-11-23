"""Timetable and substitutions."""

from datetime import date, timedelta

from ..errors import MobiError
from ..models import (
    NamedRef,
    Substitution,
    TimetableEntry,
)
from ..parsers.timetable import (
    parse_substitutions,
    parse_timetable_week,
    parse_timetable_week_start,
    parse_timetable_weeks,
)
from .core import TTL, Cached, ServiceCore, once


class NoSuchWeek(MobiError):
    """The school offers no timetable week for the requested day."""


class TimetableMixin(ServiceCore):
    def timetable_week(self, day: date, refresh: bool = False) -> Cached[TimetableEntry]:
        """The basic plan (plan lekcji) of the week holding `day`, with the school's marks."""
        default: list[str] = []  # the options page, kept when this call fetched it
        first = once(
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
