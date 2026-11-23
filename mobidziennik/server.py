"""MCP server: tool definitions and transports."""

import argparse
from collections.abc import Callable
from datetime import date
from functools import cache, wraps
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import render
from .config import Settings
from .errors import MobiError
from .service import Service, open_service

mcp = MCPServer("mobi-mcp")
READ_ONLY = ToolAnnotations(read_only_hint=True)

Subject = Annotated[
    str | None, Field(description="Exact subject name (przedmiot), any letter case.")
]
Term = Annotated[
    int | None, Field(ge=1, description="Term number (okres), e.g. 1 or 2. Default: current.")
]
From = Annotated[str | None, Field(description="First day, ISO date, inclusive.")]
To = Annotated[str | None, Field(description="Last day, ISO date, inclusive.")]
Limit = Annotated[int, Field(description="Rows to return, 1 to 100.")]
Refresh = Annotated[bool, Field(description="Fetch from the school even if the store is fresh.")]


@cache
def service() -> Service:
    return open_service(Settings.from_env())


def _school_errors[**P, R](call: Callable[P, R]) -> Callable[P, R]:
    """Turn source errors into tool errors the model can read."""

    @wraps(call)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return call(*args, **kwargs)
        except MobiError as error:
            raise ToolError(str(error)) from None

    return wrapper


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@_school_errors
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
    """List grades (oceny), newest first: ID, date, subject, grade, weight, category, teacher.
    With final_only, list the term's final grades (oceny klasyfikacyjne) instead."""
    limit = render.clamp_limit(limit)
    start, end = render.date_range(from_, to)
    if final_only:
        if start or end:
            raise render.ToolInputError(
                "Final grades have no date. Remove from_ and to, or set final_only to false."
            )
        (finals, fetched_at, stale), subjects = service().final_grades(term, refresh)
        if subject:
            subject = render.pick(subject, subjects, "subject")
        lines = [render.final_grade_line(g) for g in finals if subject in (None, g.subject.name)]
        return render.rows(lines, len(lines), limit, fetched_at, stale)
    (grades, fetched_at, stale), subjects = service().grades(term, refresh)
    if subject:
        subject = render.pick(subject, subjects, "subject")
    matching = [
        g
        for g in grades
        if subject in (None, g.subject) and render.within(render.grade_day(g), start, end)
    ]
    # Undated grades last; the sort is stable, so ties keep the page order.
    matching.sort(key=lambda g: render.grade_day(g) or date.min, reverse=True)
    lines = [render.grade_line(g) for g in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def main() -> None:
    parser = argparse.ArgumentParser(description="mobiDziennik MCP server (read-only).")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
