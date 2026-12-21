from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.homework import parse_homework_detail, parse_homework_list

FIXTURES = Path(__file__).parent / "fixtures" / "homework"


def page(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_current_list() -> None:
    rows, next_href = parse_homework_list(page("zadaniadomowe.html"))
    assert len(rows) == 2 and next_href is None
    first = rows[0]
    assert first.source_ref is not None and first.source_ref.source_key == "10189"
    assert first.subject is not None
    assert first.subject.name == "pracownia programowania aplikacji mobilnych"
    assert first.author is not None and first.author.name == "Osoba49 Osoba26"
    assert first.due is not None and first.due.kind == "timed"
    assert str(first.due.start) == "2026-11-12 08:00:00+01:00"
    assert first.assigned_at is not None and first.assigned_at.day == 29
    assert first.status_raw == "nie"
    assert first.detail_href == (
        "/dziennik/wyslijzadanie/?id_zadania=10189&uczen=10083&o=zadaniadomowe"
    )


def test_archive_list_rows_keep_the_page_context() -> None:
    rows, next_href = parse_homework_list(page("zadaniadomowearchiwalne.html"))
    assert len(rows) == 9 and next_href is None
    assert rows[0].status_raw == "tak"
    assert rows[0].detail_href == (
        "/dziennik/wyslijzadanie/?id_zadania=10191&uczen=10083&o=zadaniadomowe&strona=1"
    )


def test_detail_with_answers() -> None:
    task, answers = parse_homework_detail(page("zadanie.html"))
    assert task.subject is not None and task.subject.name == "pracownia podstaw programowania"
    assert task.description is not None and task.description.startswith("Tekst275 z 3")
    assert "\n" in task.description
    assert task.attachments == [] and not task.content_incomplete
    assert task.status_raw == "tak"
    assert len(answers) == 1
    assert answers[0].body_text is not None and answers[0].body_text.startswith("2.")
    assert answers[0].submitted_at is not None and answers[0].submitted_at.hour == 22
    assert "new answer" not in (task.description or "")


def test_detail_with_attachments() -> None:
    task, answers = parse_homework_detail(page("zadanie-zalacznik.html"))
    assert answers == []
    assert task.attachments is not None and len(task.attachments) == 1
    file = task.attachments[0]
    assert file.source_ref is not None
    assert file.source_ref.source_key == (
        "/dziennik/wyslijzadanie/?id_zadania=10189&uczen=10083&zalacznik=10200"
    )
    assert file.size_bytes == round(159.11 * 1024)


def test_detail_with_an_iframe_is_marked_incomplete() -> None:
    html = page("zadanie.html").replace(
        "<p>1. Tekst277</p>", '<p>1.</p><iframe src="https://school.example/x"></iframe>'
    )
    task, _ = parse_homework_detail(html)
    assert task.content_incomplete is True


def test_editor_iframe_is_not_content() -> None:
    task, _ = parse_homework_detail(page("zadanie-zalacznik.html"))
    assert not task.content_incomplete


@pytest.mark.parametrize("parse", [parse_homework_list, parse_homework_detail])
def test_login_page_and_unknown_layout_raise(parse) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(MobiError, match="login"):
        parse('<form><input type="password"></form>')
    with pytest.raises(MobiError, match="parser needs an update"):
        parse("<html><body><div id='content'></div></body></html>")


EMPTY_LIST = """<div id="content"><a name="tresc"></a>
<h1>Nowak Jan - najbliższe zadania domowe</h1>
        Brak zadań domowych.
</div>"""


def test_no_homework_notice_is_an_empty_list() -> None:
    assert parse_homework_list(EMPTY_LIST) == ([], None)


@pytest.mark.parametrize(
    "html",
    [
        EMPTY_LIST.replace("Brak zadań domowych.", ""),
        EMPTY_LIST.replace("Brak zadań domowych.", "<table><tr><td>x</td></tr></table>"),
        EMPTY_LIST.replace("</div>", "<table><tr><td>x</td></tr></table></div>"),
    ],
    ids=["no notice", "other table", "notice next to a table"],
)
def test_list_is_empty_only_when_the_notice_stands_alone(html: str) -> None:
    with pytest.raises(MobiError, match="unknown layout"):
        parse_homework_list(html)


def test_list_row_without_an_id_is_a_layout_error() -> None:
    html = page("zadaniadomowe.html").replace('id_zadania="10189"', 'x="10189"', 1)
    assert html != page("zadaniadomowe.html")
    with pytest.raises(MobiError):
        parse_homework_list(html)


def test_sort_key_puts_upcoming_first_then_past_newest_first_then_undated() -> None:
    from datetime import date

    from mobidziennik.models import AllDayPeriod, Assignment
    from mobidziennik.render import homework_sort_key

    def task(day: date | None) -> Assignment:
        return Assignment(title="t", due=AllDayPeriod(start=day, end=day) if day else None)

    today = date(2026, 11, 23)
    days = [date(2026, 11, 1), None, date(2026, 12, 5), date(2026, 11, 20), date(2026, 11, 23)]
    order = sorted((task(d) for d in days), key=lambda t: homework_sort_key(t, today))
    assert [t.due.start if t.due else None for t in order] == [
        date(2026, 11, 23),
        date(2026, 12, 5),
        date(2026, 11, 20),
        date(2026, 11, 1),
        None,
    ]


def test_file_sent_with_an_answer_is_an_attachment() -> None:
    link = (
        '<a class="link1" href="https://school.example/dziennik/wyslijzadanie/'
        '?id_rozwiazania=10300&amp;uczen=10083&amp;zalacznik_rozwiazania=10400">a.py</a>'
    )
    html = page("zadanie.html")
    marker = "<td>Załączniki:</td>\n<td>"
    assert html.count(marker) == 2
    head, _, tail = html.rpartition(marker)  # the last one belongs to the answer
    _, answers = parse_homework_detail(head + marker + link + tail)
    [file] = answers[-1].attachments or []
    assert file.source_ref is not None and file.source_ref.source_key == (
        "/dziennik/wyslijzadanie/?id_rozwiazania=10300&uczen=10083&zalacznik_rozwiazania=10400"
    )
