"""Exams (sprawdziany)."""

from ..models import Assessment
from ..parsers.exams import parse_exams
from .core import TTL, Cached, ServiceCore

EXAM_PATHS = {"current": "/dziennik/sprawdziany", "archive": "/dziennik/sprawdzianyarchiwalne/"}


class ExamsMixin(ServiceCore):
    MAX_EXAM_PAGES = 10  # archive pages per call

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
