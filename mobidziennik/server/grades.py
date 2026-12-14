from datetime import date
from typing import Annotated

from pydantic import Field

from .. import render
from ..models import ClassificationGrade, Grade
from ..service import Cached
from . import core
from .core import READ_ONLY, From, Limit, Refresh, Subject, Term, To, mcp, school_errors

GRADES_PAGE = "/dziennik/oceny"
AVERAGE_NOTE = (
    "Averages computed here from the register's values and weights; "
    "marks without a value are skipped."
)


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
    summary: Annotated[
        bool,
        Field(
            description="One short line per subject with all its marks, instead of one row "
            "per grade. Use it for an overview of every subject."
        ),
    ] = False,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List grades (oceny), newest first: ID, date, subject, grade, weight, category,
    what the grade is for (opis), teacher. A mark like 5- also shows the register's numeric
    value (wartość oceny), as (= 4.75).
    Without from_ and to, a weighted average per subject follows the rows.
    With summary, list every subject on one line with its marks, oldest first.
    With final_only, list the term's final grades (oceny klasyfikacyjne) instead."""
    limit = render.clamp_limit(limit)
    if final_only:
        finals, fetched_at, stale = find_final_grades(subject, term, from_, to, refresh)
        lines = [render.final_grade_line(g) for g in finals]
        return render.rows(lines, len(lines), limit, fetched_at, stale, core.page(GRADES_PAGE))
    matching, fetched_at, stale = find_grades(subject, term, from_, to, refresh)
    if summary:
        # Every subject fits: a line per subject is far below the size of a row per grade.
        lines = render.summary_lines(matching)
        notes = [*render.average_lines(matching), AVERAGE_NOTE, core.page(GRADES_PAGE)]
        return render.rows(lines, len(lines), len(lines), fetched_at, stale, "\n".join(notes))
    lines = [render.grade_line(g) for g in matching[:limit]]
    notes = [core.page(GRADES_PAGE)]
    if not (from_ or to):  # an average of part of a term would mislead
        notes = [*render.average_lines(matching), AVERAGE_NOTE, *notes]
    return render.rows(lines, len(matching), limit, fetched_at, stale, "\n".join(notes))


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
