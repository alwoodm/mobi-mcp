import re

from bs4 import BeautifulSoup, Tag

from ..errors import MobiError
from ..models import MessageSummary, SourceRef
from .grades import logged_in, text

_LAYOUT = "The messages page has an unknown layout; the parser needs an update."
_COUNT = re.compile(r"\d+")


def _cells(row: Tag) -> list[Tag]:
    return row.find_all("td", recursive=False)


def _party(cell: Tag) -> str | None:
    """The sender; for a sent message the recipient names from the tooltip."""
    info = cell.select_one("a.info")
    if info is None:
        return text(cell) or None
    tip = info.find("span")
    if isinstance(tip, Tag):
        if label := tip.find("strong"):
            label.extract()  # "Odbiorcy wiadomości:"
        return text(tip) or None
    return text(info) or None


def parse_message_list(html: str) -> tuple[list[MessageSummary], str | None]:
    """The rows of an inbox or sent page and the href of the next page, if any."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    table = soup.select_one("table.spis")
    if table is None:
        raise MobiError(_LAYOUT)
    headers = [text(th) for th in table.select("th")]
    # The inbox has a read column and a sender; the sent list has recipients.
    received = "Nadawca" in headers
    if not received and "Odbiorcy" not in headers:
        raise MobiError(_LAYOUT)
    width = 7 if received else 5
    messages: list[MessageSummary] = []
    for row in table.select("tr.podswietl[rel]"):
        cells = _cells(row)
        if len(cells) != width:
            raise MobiError(_LAYOUT)
        read: bool | None = None
        if received:
            state = text(cells[5]).split(" ")[0]
            if state not in ("Tak", "Nie"):
                raise MobiError(_LAYOUT)
            read = state == "Tak"
        number = _COUNT.search(text(cells[1].select_one("strong")))
        folder = "inbox" if received else "sent"
        messages.append(
            MessageSummary(
                source_ref=SourceRef(
                    origin="mobidziennik",
                    namespace=f"messages_{folder}",
                    scope_key=folder,
                    source_key=str(row["rel"]),
                ),
                subject=text(cells[0]),
                party=_party(cells[3] if received else cells[2]),
                date_raw=" ".join(text(cells[4 if received else 3]).split()) or None,
                is_read=read,
                attachment_count=int(number[0]) if number else 0,
            )
        )
    current = soup.select_one(".stronnicowanie a.button-current")
    following = current.find_next_sibling("a") if current else None
    href = following.get("href") if following else None
    return messages, str(href) if href else None
