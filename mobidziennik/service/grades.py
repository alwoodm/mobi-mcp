"""Grades and final grades."""

from collections.abc import Callable

from pydantic import BaseModel

from ..models import (
    ClassificationGrade,
    Grade,
    NamedRef,
)
from ..parsers.grades import parse_final_grades, parse_grade_subjects, parse_grades
from .core import TTL, ServiceCore, WithSubjects, once


def _term_params(term: int | None) -> dict[str, str]:
    return {} if term is None else {"semestr": str(term)}


class GradesMixin(ServiceCore):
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
        html = once(lambda: self._session.get("/mobile/oceny", params))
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
