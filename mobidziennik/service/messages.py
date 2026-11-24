"""Messages (wiadomości)."""

import re
from datetime import date
from urllib.parse import parse_qsl, urlsplit

import httpx

from ..errors import MobiError, UnknownId
from ..models import (
    Message,
    MessageSummary,
    NamedRef,
    SourceRef,
)
from ..normalization import ANY_MONTHS
from ..parsers.messages import parse_message, parse_message_list
from .core import TTL, Cached, ServiceCore, once

MAX_ATTENDANCE_WEEKS = 8
# The list pages of each mailbox folder; the pagination links stay inside them.
MESSAGE_PATHS = {"inbox": "/dziennik/wiadomosci/", "sent": "/dziennik/wiadomosciwyslane/"}
# Body pages; only the id is sent. Opening an inbox message marks it as read.
MESSAGE_BODY_PATHS = {"inbox": "/dziennik/wiadodebrana", "sent": "/dziennik/wiadwyslana/"}
# The only query keys a next-page link may carry: sorting and the folder's page number.
# Anything else (kosz=, skasuj, ...) is a write variant of the view and is never sent.
MESSAGE_PAGE_KEYS = {"inbox": "odebrane", "sent": "wyslane"}
MESSAGE_SORT_KEYS = {"sortuj_wg", "sortuj_typ"}
WEEKDAYS = ("pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz.")
_MESSAGE_DAY = re.compile(r"(\w+\.), (\d{1,2}) (\w+),")


class MessagesMixin(ServiceCore):
    MESSAGE_PAGE_ROWS = 20  # rows the school shows per list page
    MAX_MESSAGE_PAGES = 10  # hard cap per call

    def message_day(self, message: MessageSummary) -> date | None:
        """The list shows no year: take the latest one whose weekday matches the abbreviation."""
        match = _MESSAGE_DAY.search(message.date_raw or "")
        if not match or match[1] not in WEEKDAYS or match[3] not in ANY_MONTHS:
            return None
        today = self.today()
        for year in range(today.year, today.year - 8, -1):
            try:
                day = date(year, ANY_MONTHS[match[3]], int(match[2]))
            except ValueError:
                continue
            if day <= today and WEEKDAYS[day.weekday()] == match[1]:
                return day
        return None

    def messages(
        self, folder: str, pages: int, refresh: bool = False
    ) -> tuple[Cached[MessageSummary], bool]:
        """The newest messages (wiadomości) of `folder`, `pages` list pages at most.

        Also whether a next page was still offered after the last one fetched.
        Follows the page's own next link; never opens a message.
        """
        pages = min(pages, self.MAX_MESSAGE_PAGES)
        base = MESSAGE_PATHS[folder]
        page_key = MESSAGE_PAGE_KEYS[folder]

        def crawl() -> tuple[list[MessageSummary], bool]:
            found: list[MessageSummary] = []
            path, params, page = base, {}, 1
            for _ in range(pages):
                rows, href = parse_message_list(self._session.get(path, params))
                found += rows
                if href is None:
                    return found, False
                params, page = self._next_message_page(href, base, page_key, page)
            return found, True

        crawled = once(crawl)
        result = self._cached(
            "messages",
            f"folder={folder};pages={pages}",
            TTL["messages"],
            lambda: crawled()[0],
            MessageSummary,
            # Inbox and sent IDs are separate number spaces: scope them by folder.
            lambda m: f"{folder}|{m.source_ref.source_key}" if m.source_ref else "",
            refresh=refresh,
        )
        # One crawl feeds both snapshots; the empty list means "nothing was left out".
        left_out, _, _ = self._cached(
            "messages_capped",
            f"folder={folder};pages={pages}",
            TTL["messages"],
            lambda: [NamedRef(name="capped")] if crawled()[1] else [],
            NamedRef,
            lambda n: n.name,
            refresh=refresh,
        )
        return result, bool(left_out)

    def message(self, id: str, folder: str, refresh: bool = False) -> Cached[Message]:
        """One message with its body (treść); registers its attachments as `att:` IDs."""
        not_found = UnknownId(
            f"No {folder} message {id!r}. Use list_messages to find a valid ID and folder."
        )
        if not id.isascii() or not id.isdigit():
            raise not_found

        def fetch() -> list[Message]:
            try:
                message = parse_message(self._session.get(MESSAGE_BODY_PATHS[folder], {"id": id}))
            except httpx.HTTPStatusError as error:
                if error.response.is_client_error:
                    raise not_found from None
                raise
            files = message.attachments or []
            owner = f"{folder}-{id}"
            self.register_attachments("message", owner, files)
            # The cached message keeps the ID, never the link: the attachments section owns links.
            message.attachments = [
                f.model_copy(
                    update={
                        "source_ref": SourceRef(
                            origin="mobidziennik",
                            namespace="attachment_id",
                            scope_key="message",
                            source_key=f"att:message:{owner}:{n}",
                        )
                    }
                )
                for n, f in enumerate(files)
            ]
            return [message]

        result = self._cached(
            "message",
            f"folder={folder};id={id}",
            TTL["message"],
            fetch,
            Message,
            lambda _: f"{folder}|{id}",
            refresh=refresh,
        )
        return result

    @staticmethod
    def _next_message_page(
        href: str, base: str, page_key: str, page: int
    ) -> tuple[dict[str, str], int]:
        """Query of the next list page; only sorting and a higher page number are accepted."""
        link = urlsplit(href)
        query = parse_qsl(link.query, keep_blank_values=True)
        params = dict(query)
        number = params.get(page_key, "")
        if (
            link.path != base
            or len(params) != len(query)
            or not set(params) <= MESSAGE_SORT_KEYS | {page_key}
            or not number.isascii()
            or not number.isdigit()
            or int(number) <= page
        ):
            raise MobiError(
                f"The messages page links to an unexpected address ({href}); "
                "the parser needs an update."
            )
        return params, int(number)
