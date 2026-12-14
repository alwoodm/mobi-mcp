from bs4 import BeautifulSoup

from ..errors import LayoutError
from ..models import Announcement
from .grades import logged_in, text

_LAYOUT = "The announcements page has an unknown layout; the parser needs an update."


def parse_announcements(html: str) -> list[Announcement]:
    """The announcements (komunikaty) on the page; title and body only, the page shows no more."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    heading = soup.select_one("#content h1")
    if heading is None or text(heading) != "Komunikaty":
        raise LayoutError(_LAYOUT)
    found: list[Announcement] = []
    for item in soup.select("#content .komunikat"):
        title = text(item.select_one(".komunikat-tytul"))
        if not title:
            raise LayoutError(_LAYOUT)
        found.append(
            Announcement(title=title, body_text=text(item.select_one(".komunikat-tresc")) or None)
        )
    # The "no announcements" notice is the only proof that an empty page is really empty.
    if not found and soup.select_one("#content #brak") is None:
        raise LayoutError(_LAYOUT)
    return found
