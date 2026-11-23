from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.announcements import parse_announcements

FIXTURES = Path(__file__).parent / "fixtures" / "announcements"
# The saved pages show no announcement; this is the layout the page's own CSS classes describe.
ITEM = (
    '<div class="komunikat"><div class="komunikat-tytul">Trip</div>'
    '<div class="komunikat-tresc"><p>Bring <b>lunch</b>.</p></div></div>'
)


def test_empty_page_is_an_empty_list() -> None:
    assert parse_announcements((FIXTURES / "komunikaty.html").read_text()) == []


def test_items_are_read_from_the_page() -> None:
    html = (FIXTURES / "komunikaty.html").read_text()
    html = html.replace('<div id="brak">Brak komunikatów</div>', ITEM * 2)
    items = parse_announcements(html)
    assert len(items) == 2
    assert items[0].title == "Trip" and items[0].body_text == "Bring lunch ."
    assert items[0].author is None and items[0].published_at is None


def test_login_page_raises() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_announcements('<form><input type="password"></form>')


def test_unknown_layout_raises() -> None:
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_announcements("<html><body><div id='content'><h1>Other</h1></div></body></html>")
    html = (FIXTURES / "komunikaty.html").read_text().replace("Brak komunikatów", "")
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_announcements(html.replace('<div id="brak"></div>', ""))
