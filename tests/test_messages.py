from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.messages import parse_message, parse_message_list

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
    assert first.date_raw == "wt., 10 Tekst149, 13:44"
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


def test_message_without_attachment() -> None:
    message = parse_message(page("odebrana.html"))
    assert message.subject == "Osoba91"
    assert message.sender is not None and message.sender.name == "Osoba33 Osoba32 (Nauczyciel)"
    assert message.body_text is not None
    assert message.body_text.splitlines()[0] == "Osoba142 Osoba143,"
    assert "nadawca" not in message.body_text
    assert message.attachments == [] and message.recipients is None


def test_message_with_several_attachments_keeps_exact_relative_links() -> None:
    message = parse_message(page("odebrana-4-zalaczniki.html"))
    assert message.attachments is not None and len(message.attachments) == 4
    first = message.attachments[0]
    assert first.filename == "Tekst210" and first.size_bytes == round(69.61 * 1024)
    assert first.source_ref is not None
    assert first.source_ref.source_key == "/dziennik/wiadodebrana/?id=10148&zalacznik=10181"
    assert message.attachments[3].size_bytes == round(3.10187 * 1024 * 1024)


def test_message_formatting_and_links_become_plain_text() -> None:
    body = parse_message(page("odebrana-4-zalaczniki.html")).body_text
    assert body is not None
    assert "https://external.example/plik7.com" in body and "(https://" not in body
    assert "- Osoba32 Osoba93 – Tekst201" in body
    assert "<" not in body and "\n\n\n" not in body


def test_link_text_differing_from_the_address_keeps_both() -> None:
    html = page("odebrana.html").replace(
        "<p>Osoba144,</p>", '<p>See <a href="https://x.example/a">here</a></p>', 1
    )
    assert "See here (https://x.example/a)" in (parse_message(html).body_text or "")


def test_sent_message_has_recipients_and_attachment() -> None:
    message = parse_message(page("wyslana-zalacznik.html"))
    assert message.recipients is not None and len(message.recipients) == 1
    assert message.recipients[0].person.name == "Osoba31 Osoba30"
    assert message.recipients[0].is_read is True
    assert message.attachments is not None and len(message.attachments) == 1
    assert message.attachments[0].size_bytes == round(0.991 * 1024 * 1024)
    assert message.subject.startswith("Osoba92")


def test_message_login_page_and_unknown_layout_raise() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_message('<form><input type="password"></form>')
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_message("<html><body><p>hi</p></body></html>")


def test_attachment_link_to_another_address_is_refused() -> None:
    html = page("odebrana-4-zalaczniki.html").replace(
        "https://school.example/dziennik/wiadodebrana/?id=10148&amp;zalacznik=10181",
        "https://school.example/dziennik/wiadomosci/?skasuj=1",
    )
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_message(html)


@pytest.mark.parametrize("key", ["skasuj=1&x", "kosz="])
def test_attachment_link_with_a_write_key_is_refused(key: str) -> None:
    html = page("odebrana-4-zalaczniki.html").replace("zalacznik=10181", key)
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_message(html)


def test_recipients_table_with_a_changed_row_is_an_error() -> None:
    html = page("wyslana-zalacznik.html")
    start = html.index("<td", html.index("spis"))
    end = html.index("</td>", start) + 5
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_message(html[:start] + html[end:])


def test_list_page_instead_of_a_message_means_an_unknown_id() -> None:
    with pytest.raises(MobiError, match="no such message in this folder"):
        parse_message(page("odebrane-strona-1.html"))
