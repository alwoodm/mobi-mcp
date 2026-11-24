import json
from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.calendar import parse_calendar, parse_calendar_event

FIXTURES = Path(__file__).parent / "fixtures" / "calendar"


def page(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_table_page_lists_every_event_with_its_id() -> None:
    events = parse_calendar(page("kalendarz.html"))
    assert len(events) == 26
    first, ranged = events[0], events[4]
    assert first.source_ref is not None and first.source_ref.source_key == "10207"
    assert str(first.period.start) == "2026-09-01"
    assert first.kind_raw == "Osoba129 Osoba130 Osoba131"
    assert first.description == "Osoba129 Osoba130 Osoba131"
    assert (str(ranged.period.start), str(ranged.period.end)) == ("2026-11-12", "2026-11-13")
    assert first.detail_form is None


def test_event_array_splits_the_combined_id_the_server_sends() -> None:
    items = [
        {"id": "sprawdzian;7;55", "title": "Test", "start": "2026-11-30"},
        {"id": "kalendarz;7;", "title": "Note", "start": "2026-11-30"},
    ]
    html = f"<html><script>x({{ events: {json.dumps(items)}, lang: 'pl' }});</script></html>"
    test, note = parse_calendar(html)
    assert test.detail_form == {"typ": "sprawdzian", "uczen": "7", "id": "55"}
    assert test.source_ref and test.source_ref.source_key == "55"
    assert note.detail_form is None and note.source_ref is None  # the page asks for no details


def test_event_array_gives_ids_and_detail_form() -> None:
    items = [
        {
            "id": "55",
            "title": "Trip",
            "comment": "Bring lunch",
            "start": "2026-09-22",
            "end": "2026-09-24",
            "typ": "102",
            "uczen": "7",
        },
        {"id": "", "title": "Holiday", "start": "2026-11-01", "end": "2026-11-01", "typ": "1"},
    ]
    script = f"$(x).fullCalendar({{ events: {json.dumps(items)}, lang: 'pl' }});"
    html = f"<html><script>{script}</script></html>"
    trip, holiday = parse_calendar(html)
    assert trip.detail_form == {"typ": "102", "uczen": "7", "id": "55"}
    assert trip.description == "Bring lunch" and str(trip.period.end) == "2026-09-24"
    assert trip.kind_raw is None  # typ is a form code, not a category name
    assert holiday.is_synthetic is True and holiday.detail_form is None
    assert holiday.source_ref is None


def test_login_page_and_unknown_layout_raise() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_calendar('<input type="password">')
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_calendar("<html><body><p>hello</p></body></html>")
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_calendar("<script>events: [not json]</script>")


def test_detail_pages() -> None:
    title, body = parse_calendar_event(page("szczegol-sprawdzian.html"))
    assert title.startswith("4 Osoba18 - matematyka")
    assert body is not None and "Rodzaj: kartkówka" in body and "Zamknij" not in body
    assert "wpisał" not in body
    title, body = parse_calendar_event(page("szczegol-wycieczka.html"))
    assert title == "Wycieczka"
    assert body is not None and "Termin: 2026-09-22 - 2026-09-24" in body


def test_event_with_no_details() -> None:
    title, body = parse_calendar_event(
        '<a class="zamknij" href="javascript:void(0)">X</a><h1>Holiday</h1>'
    )
    assert (title, body) == ("Holiday", None)


def test_empty_detail_response_raises() -> None:
    with pytest.raises(MobiError, match="empty detail response"):
        parse_calendar_event("  ")
