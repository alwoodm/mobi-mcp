from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.messages import parse_message_list

FIXTURES = Path(__file__).parent / "fixtures" / "messages"


def page(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_inbox_page_rows_and_next_link() -> None:
    messages, next_href = parse_message_list(page("odebrane-strona-1.html"))
    assert len(messages) == 20
    first = messages[0]
    assert first.source_ref is not None and first.source_ref.source_key == "10114"
    assert first.subject == "Osoba91"
    assert first.party == "Osoba33 Osoba32 (Nauczyciel)"
    assert first.date_raw == "wt., 10 Tekst153, 13:44"
    assert first.is_read is True
    assert first.attachment_count == 0
    assert messages[1].attachment_count == 1
    assert next_href is not None and next_href.endswith("&odebrane=2")


def test_sent_page_has_recipients_and_no_read_flag() -> None:
    messages, next_href = parse_message_list(page("wyslane.html"))
    assert messages[0].party == "Osoba106 Osoba107"
    assert messages[0].is_read is None
    assert messages[2].attachment_count == 1
    assert next_href is None


def test_last_page_has_no_next_link() -> None:
    messages, next_href = parse_message_list(page("odebrane-strona-4.html"))
    assert len(messages) == 5
    assert next_href is None


def test_unread_row_is_flagged() -> None:
    html = page("odebrane-strona-4.html").replace(
        'Tak <span class="wiadomosc_przeczytana">', "Nie <span>", 1
    )
    assert parse_message_list(html)[0][0].is_read is False


def test_login_page_raises() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_message_list('<form><input type="password"></form>')


def test_unknown_layout_raises() -> None:
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_message_list("<html><body><p>hi</p></body></html>")
