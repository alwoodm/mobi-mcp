from typing import Annotated

from pydantic import Field

from .. import render
from ..models import Assessment
from ..service import Cached
from ..service.exams import EXAM_PATHS
from . import core
from .core import READ_ONLY, From, Limit, Refresh, Subject, To, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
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
    kind, full topic, teacher. Without dates only today and later are listed."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_exams(subject, from_, to, include_archived, refresh)
    lines = [render.exam_line(e) for e in matching[:limit]]
    page = core.page(EXAM_PATHS["current"])
    return render.rows(lines, len(matching), limit, fetched_at, stale, page)


def find_exams(
    subject: str | None, from_: str | None, to: str | None, include_archived: bool, refresh: bool
) -> Cached[Assessment]:
    start, end = render.date_range(from_, to)
    if start is None and end is None:
        start = core.service().today()
    exams, fetched_at, stale = core.service().exams(include_archived, refresh)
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
