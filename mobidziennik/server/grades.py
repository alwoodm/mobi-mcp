from datetime import date
from typing import Annotated

from pydantic import Field

from .. import render
from ..models import ClassificationGrade, Grade
from ..service import Cached
from . import core
from .core import READ_ONLY, From, Limit, Refresh, Subject, Term, To, mcp, school_errors

GRADES_PAGE = "/dziennik/oceny"


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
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
    """List grades (oceny), newest first: ID, date, subject, grade, weight, category,
    what the grade is for (opis), teacher.
    With final_only, list the term's final grades (oceny klasyfikacyjne) instead."""
    limit = render.clamp_limit(limit)
    if final_only:
        finals, fetched_at, stale = find_final_grades(subject, term, from_, to, refresh)
        lines = [render.final_grade_line(g) for g in finals]
        return render.rows(lines, len(lines), limit, fetched_at, stale, core.page(GRADES_PAGE))
    matching, fetched_at, stale = find_grades(subject, term, from_, to, refresh)
    lines = [render.grade_line(g) for g in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale, core.page(GRADES_PAGE))


# The find_* functions hold each tool's filters and order; the REST API (api.py) reuses them.
def find_final_grades(
    subject: str | None, term: int | None, from_: str | None, to: str | None, refresh: bool
) -> Cached[ClassificationGrade]:
    start, end = render.date_range(from_, to)
    if start or end:
        raise render.ToolInputError(
            "Final grades have no date. Remove from_ and to, or set final_only to false."
        )
    (finals, fetched_at, stale), subjects = core.service().final_grades(term, refresh)
    if subject:
        subject = render.pick(subject, subjects, "subject")
    return [g for g in finals if subject in (None, g.subject.name)], fetched_at, stale


def find_grades(
    subject: str | None, term: int | None, from_: str | None, to: str | None, refresh: bool
) -> Cached[Grade]:
    start, end = render.date_range(from_, to)
    (grades, fetched_at, stale), subjects = core.service().grades(term, refresh)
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
