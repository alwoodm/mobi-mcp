from typing import Annotated

from pydantic import Field

from .. import render
from ..models import MessageSummary
from ..service import Cached
from ..service.messages import MESSAGE_BODY_PATHS
from . import core
from .core import READ_ONLY, From, Limit, Refresh, To, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def list_messages(
    folder: Annotated[str, Field(description="inbox (odebrane) or sent (wysłane).")] = "inbox",
    unread_only: Annotated[bool, Field(description="Only unread messages (inbox only).")] = False,
    sender: Annotated[
        str | None, Field(description="Part of the sender, or of a recipient in sent.")
    ] = None,
    query: Annotated[
        str | None, Field(description="Text in the subject or sender, any letter case.")
    ] = None,
    from_: From = None,
    to: To = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List messages (wiadomości), newest first: ID, date, sender, subject, read state,
    attachments. Never opens a message. Filters search only the newest 10 list pages."""
    limit = render.clamp_limit(limit)
    (matching, fetched_at, stale), note = find_messages(
        folder, unread_only, sender, query, from_, to, limit, refresh
    )
    lines = [render.message_line(m) for m in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale, note)


def find_messages(
    folder: str,
    unread_only: bool,
    sender: str | None,
    query: str | None,
    from_: str | None,
    to: str | None,
    limit: int,
    refresh: bool,
) -> tuple[Cached[MessageSummary], str | None]:
    """The matching messages, newest first, and a note when the search did not see them all."""
    start, end = render.date_range(from_, to)
    folder = render.pick(folder, ("inbox", "sent"), "folder")
    if unread_only and folder == "sent":
        raise render.ToolInputError(
            "Sent messages have no read state. Remove unread_only or use folder inbox."
        )
    svc = core.service()
    filtered = bool(unread_only or sender or query or start or end)
    pages = svc.MAX_MESSAGE_PAGES if filtered else -(-limit // svc.MESSAGE_PAGE_ROWS)
    (found, fetched_at, stale), capped = svc.messages(folder, pages, refresh)
    matching = [
        m
        for m in found
        if (not unread_only or m.is_read is False)
        and (not sender or sender.casefold() in (m.party or "").casefold())
        and (not query or query.casefold() in f"{m.subject} {m.party or ''}".casefold())
        and render.within(svc.message_day(m), start, end)
    ]
    # A next page was still offered: older messages exist that the search never saw.
    note = (
        f"The search covered only the newest {len(found)} messages."
        if filtered and capped
        else None
    )
    return (matching, fetched_at, stale), note


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_message(
    id: Annotated[str, Field(description="Message ID from list_messages.")],
    folder: Annotated[str, Field(description="inbox (odebrane) or sent (wysłane).")] = "inbox",
    max_chars: Annotated[int, Field(ge=1, description="Longest body to return.")] = 6000,
    refresh: Refresh = False,
) -> str:
    """Show one message (wiadomość): sender, recipients (sent only), body and attachment IDs.
    Opening a message marks it as read on the school server."""
    folder = render.pick(folder, ("inbox", "sent"), "folder")
    (message, *_), fetched_at, stale = core.service().message(id, folder, refresh)
    lines = render.message(id, message, max_chars)
    lines.append(core.page(f"{MESSAGE_BODY_PATHS[folder]}?id={id}"))
    lines.append(render.freshness(fetched_at, stale))
    return "\n".join(lines)
