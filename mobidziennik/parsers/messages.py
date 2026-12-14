import re
from urllib.parse import parse_qsl, urlsplit

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString

from ..errors import LayoutError, UnknownId
from ..models import (
    Attachment,
    Message,
    MessageRecipient,
    MessageSummary,
    NamedRef,
    SourceRef,
)
from .grades import logged_in, text

_LAYOUT = "The messages page has an unknown layout; the parser needs an update."
_COUNT = re.compile(r"\d+")
_BODY_LAYOUT = "The message page has an unknown layout; the parser needs an update."
_SIZE = re.compile(r"\(([\d.]+) (B|KB|MB|GB)\)")
_UNITS = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}
_ATTACHMENT_PATHS = ("/dziennik/wiadodebrana/", "/dziennik/wiadwyslana/")
_SENDER = re.compile(r"nadawca:\s*(.+)")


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
        raise LayoutError(_LAYOUT)
    headers = [text(th) for th in table.select("th")]
    # The inbox has a read column and a sender; the sent list has recipients.
    received = "Nadawca" in headers
    if not received and "Odbiorcy" not in headers:
        raise LayoutError(_LAYOUT)
    width = 7 if received else 5
    messages: list[MessageSummary] = []
    for row in table.select("tr.podswietl[rel]"):
        cells = _cells(row)
        if len(cells) != width:
            raise LayoutError(_LAYOUT)
        read: bool | None = None
        if received:
            state = text(cells[5]).split(" ")[0]
            if state not in ("Tak", "Nie"):
                raise LayoutError(_LAYOUT)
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


def plain(body: Tag) -> str:
    """Body as plain text: one line per block, list items as "- ", links as `text (url)`."""
    for link in body.select("a[href]"):
        label, href = text(link), str(link["href"])
        link.replace_with(NavigableString(label if label == href else f"{label} ({href})"))
    for br in body.select("br"):
        br.replace_with("\n")
    for item in body.select("li"):
        item.insert(0, "- ")
    for block in body.select("p, li, div, ul"):
        block.append("\n")
    lines = [" ".join(line.split()) for line in body.get_text().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _attachment(link: Tag) -> Attachment:
    parts = urlsplit(str(link.get("href", "")))
    query = parse_qsl(parts.query, keep_blank_values=True)
    # Exactly id= and zalacznik=, digits only: any other key may be a write variant.
    if (
        parts.path not in _ATTACHMENT_PATHS
        or sorted(k for k, _ in query) != ["id", "zalacznik"]
        or not all(v.isascii() and v.isdigit() for _, v in query)
    ):
        raise LayoutError(_BODY_LAYOUT)
    size = link.find("small")
    shown = _SIZE.search(text(size)) if isinstance(size, Tag) else None
    if isinstance(size, Tag):
        size.extract()
    return Attachment(
        source_ref=SourceRef(
            origin="mobidziennik",
            namespace="message_attachment",
            scope_key="message",
            # Relative on purpose: the service only ever requests it from the locked origin.
            source_key=f"{parts.path}?{parts.query}",
        ),
        filename=text(link),
        # Limitation: the page rounds sizes ("2.10 MB"), so the byte count is approximate.
        size_bytes=round(float(shown[1]) * _UNITS[shown[2]]) if shown else None,
    )


def parse_message(html: str) -> Message:
    """One message: subject, plain-text body, sender, recipients (sent only), attachments."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    body = soup.select_one("#content .wiadomosc_tresc")
    heading = soup.select_one("#content h1")
    if body is None and soup.select_one("#content .stronnicowanie"):
        # An ID the folder does not hold gets the message list back, with HTTP 200.
        raise UnknownId(
            "The school has no such message in this folder. "
            "Use list_messages to find a valid ID and folder."
        )
    if body is None or heading is None:
        raise LayoutError(_BODY_LAYOUT)
    for icon in heading.select("a.info"):
        icon.extract()  # the paperclip and its tooltip
    sender: NamedRef | None = None
    footer = body.select_one("div[style*='text-align:right']")
    if footer is not None:
        if found := _SENDER.search(footer.get_text("\n")):
            sender = NamedRef(name=" ".join(found[1].split()))  # one line: `.` stops at "\n"
        footer.extract()
    recipients: list[MessageRecipient] | None = None
    table = soup.select_one("#content table.spis")
    if table is not None:
        recipients = []
        for row in table.select("tr:not(.naglowek)"):
            cells = row.find_all("td", recursive=False)
            if len(cells) != 6:
                raise LayoutError(_BODY_LAYOUT)
            img = cells[4].find("img")
            recipients.append(
                MessageRecipient(
                    person=NamedRef(name=text(cells[1])),
                    is_read=(img.get("alt") == "tak") if img else None,
                )
            )
        if not recipients:
            raise LayoutError(_BODY_LAYOUT)
    return Message(
        subject=text(heading),
        sender=sender,
        body_text=plain(body),
        recipients=recipients,
        attachments=[_attachment(a) for a in soup.select("ul#zalaczniki a.link1")],
    )
