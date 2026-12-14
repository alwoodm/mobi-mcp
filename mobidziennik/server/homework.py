from typing import Annotated

from pydantic import Field

from .. import render
from ..models import Assignment
from ..service import Cached
from ..service.homework import HOMEWORK_PATHS
from . import core
from .core import READ_ONLY, Limit, Refresh, Subject, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def list_homework(
    subject: Subject = None,
    due_from: Annotated[str | None, Field(description="Earliest due date, ISO, inclusive.")] = None,
    due_to: Annotated[str | None, Field(description="Latest due date, ISO, inclusive.")] = None,
    include_archived: Annotated[
        bool, Field(description="Also read the archive (archiwalne), up to 10 pages.")
    ] = False,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List homework (zadania domowe), upcoming first then past newest first: ID, due date,
    subject, title start, done state, teacher. Use get_homework for the full text."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_homework(
        subject, due_from, due_to, include_archived, refresh
    )
    lines = [render.homework_line(t) for t in matching[:limit]]
    page = core.page(HOMEWORK_PATHS["current"])
    return render.rows(lines, len(matching), limit, fetched_at, stale, page)


def find_homework(
    subject: str | None,
    due_from: str | None,
    due_to: str | None,
    include_archived: bool,
    refresh: bool,
) -> Cached[Assignment]:
    start, end = render.date_range(due_from, due_to)
    tasks, fetched_at, stale = core.service().homework(include_archived, refresh)
    if subject:
        try:
            subject = render.pick(subject, [t.subject.name for t in tasks if t.subject], "subject")
        except render.ToolInputError as error:
            if include_archived:
                raise
            raise render.ToolInputError(
                f"{error} Subjects that only have archived tasks need include_archived=True."
            ) from None
    today = core.service().today()
    matching = [
        t
        for t in tasks
        if (subject is None or (t.subject and t.subject.name == subject))
        and render.within(render.homework_day(t), start, end)
    ]
    matching.sort(key=lambda t: render.homework_sort_key(t, today))
    return matching, fetched_at, stale


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_homework(
    id: Annotated[str, Field(description="Homework ID from list_homework.")],
    max_chars: Annotated[
        int,
        Field(
            ge=1, description="Longest text block; the task text and each answer are cut apiece."
        ),
    ] = 6000,
    refresh: Refresh = False,
) -> str:
    """Show one homework task (zadanie domowe): full text, existing answers and attachment IDs.
    Never sends or changes an answer."""
    (task, *_), answers, fetched_at, stale = core.service().homework_detail(id, refresh)
    lines = render.homework(id, task, answers, max_chars)
    if href := core.service().homework_href(id):
        lines.append(core.page(href))
    return "\n".join([*lines, render.freshness(fetched_at, stale)])
