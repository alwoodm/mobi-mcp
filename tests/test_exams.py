from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.exams import parse_exams

FIXTURES = Path(__file__).parent / "fixtures" / "exams"
# The sanitizer replaced the short month words the server writes ("26 lis 2026 czw. - 10:45");
# put them back. Mapping checked row by row against the saved pages.
MONTHS = {"Tekst149": "lis", "Tekst160": "paź", "Tekst177": "wrz", "Tekst391": "gru"}


def page(name: str) -> str:
    html = (FIXTURES / name).read_text()
    for token, month in MONTHS.items():
        html = html.replace(f" {token} 2026", f" {month} 2026")
    return html


def test_upcoming_list() -> None:
    rows, next_href = parse_exams(page("sprawdziany.html"))
    assert len(rows) == 5 and next_href is None
    first = rows[0]
    assert first.kind_raw == "sprawdzian" and first.kind == "test"
    assert first.subject is not None and first.subject.name == "j. polski"
    assert first.description == "Osoba39"
    assert first.author is not None and first.author.name == "Osoba38 Osoba37"
    assert str(first.period.start) == "2026-11-19 07:10:00+01:00"
    assert first.announced_at is not None and str(first.announced_at.date()) == "2026-10-22"
    assert rows[1].kind == "quiz" and rows[1].kind_raw == "kartkówka"


def test_archive_pages_link_to_the_next_one() -> None:
    first, href = parse_exams(page("archiwum-strona-1.html"))
    assert len(first) == 10
    assert href is not None and href.endswith("strona=2")
    _, href = parse_exams(page("archiwum-strona-2.html"))
    assert href is not None and href.endswith("strona=3")
    last, href = parse_exams(page("archiwum-strona-3.html"))
    assert len(last) == 5 and href is None


def test_empty_list_is_not_an_error() -> None:
    html = page("sprawdziany.html")
    start = html.index('<tr class="komorka_biala">')
    end = html.index("</tbody>")
    assert parse_exams(html[:start] + html[end:]) == ([], None)


def test_unknown_kind_keeps_raw_text() -> None:
    html = page("sprawdziany.html").replace('title="sprawdzian"', 'title="praca klasowa"')
    rows, _ = parse_exams(html)
    assert rows[0].kind_raw == "praca klasowa" and rows[0].kind == "other"


def test_login_page_and_unknown_layout_raise() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_exams('<html><body><input type="password"></body></html>')
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_exams("<html><body><div id='content'></div></body></html>")


def test_a_row_with_an_unreadable_date_raises() -> None:
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_exams((FIXTURES / "sprawdziany.html").read_text())


def test_impossible_date_raises_layout_error() -> None:
    html = page("sprawdziany.html").replace("19 lis 2026", "31 lis 2026", 1)
    with pytest.raises(MobiError, match="unknown layout"):
        parse_exams(html)


def test_live_exam_dates_with_short_month_parse() -> None:
    rows, next_href = parse_exams(page("live-sprawdziany.html"))
    assert len(rows) == 4 and next_href is None
    assert str(rows[0].period.start) == "2026-11-26 10:45:00+01:00"
    assert rows[0].subject is not None and rows[0].subject.name == "historia"
    assert rows[0].kind == "test"
    archive, href = parse_exams(page("live-sprawdzianyarchiwalne.html"))
    assert len(archive) == 10 and href is not None and href.endswith("strona=2")
    assert str(archive[0].period.start) == "2026-11-23 09:50:00+01:00"
    assert archive[0].kind == "quiz"
