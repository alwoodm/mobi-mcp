from datetime import date, timedelta

from ..errors import MobiError
from ..models import (
    AttendanceRecord,
    AttendanceSummary,
)
from ..parsers.attendance import (
    parse_attendance_mondays,
    parse_attendance_summary,
    parse_attendance_week,
    parse_attendance_week_start,
)
from .core import TTL, Cached, ServiceCore

MAX_ATTENDANCE_WEEKS = 26  # one request per week not yet stored; a term is about 20


class AttendanceMixin(ServiceCore):
    def attendance_summary(self, refresh: bool = False) -> Cached[AttendanceSummary]:
        """Attendance percentages and counts (statystyka frekwencji), one summary per period
        (I okres, II okres, Cały rok) and subject."""
        return self._cached(
            "attendance_summary",
            "all",
            TTL["attendance"],
            lambda: parse_attendance_summary(self._session.get("/dziennik/statystykafrekwencji")),
            AttendanceSummary,
            lambda s: f"{s.scope.filter_description}|{s.subject.name if s.subject else 'all'}",
            refresh=refresh,
        )

    def attendance_week(self, monday: date, refresh: bool = False) -> Cached[AttendanceRecord]:
        def fetch() -> list[AttendanceRecord]:
            html = self._session.get("/dziennik/frekwencja", {"data_poniedzialek": str(monday)})
            # A valid URL and HTTP 200 do not prove the week: check the selected option.
            shown = parse_attendance_week_start(html)
            if monday not in parse_attendance_mondays(html):
                return []  # outside the school year: the school shows another week instead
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
