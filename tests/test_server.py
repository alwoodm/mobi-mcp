import asyncio
import re
import sys
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client

from mobidziennik import render, server
from mobidziennik.models import Grade
from mobidziennik.server import core
from mobidziennik.service import Service
from mobidziennik.store import Store
from tests.test_exams import page as exam_page

ATTENDANCE = Path(__file__).parent / "fixtures" / "attendance"
FIXTURES = Path(__file__).parent / "fixtures" / "grades"
PAGES = {  # (path, sorted query) -> saved page
    ("/dziennik/statystykafrekwencji", ""): (ATTENDANCE / "statystyka.html").read_text(),
    ("/dziennik/frekwencja", "data_poniedzialek=2026-09-14"): (
        ATTENDANCE / "tydzien-2026-09-14.html"
    ).read_text(),
    ("/dziennik/frekwencja", "data_poniedzialek=2026-11-09"): (
        ATTENDANCE / "tydzien-2026-11-09.html"
    ).read_text(),
    ("/dziennik/frekwencja", "data_poniedzialek=2026-11-23"): (
        ATTENDANCE / "tydzien-2026-11-23.html"
    ).read_text(),
    ("/mobile/oceny", ""): (FIXTURES / "mobile-oceny.html").read_text(),
    ("/mobile/oceny", "koncowe=true"): (FIXTURES / "mobile-oceny-koncowe.html").read_text(),
}
TIMETABLE = Path(__file__).parent / "fixtures" / "timetable"
PAGES |= {
    ("/dziennik/planlekcji", "typ=podstawowy"): (
        TIMETABLE / "podstawowy-2026-11-09.html"
    ).read_text(),
    ("/dziennik/planlekcji", "tydzien=2026-09-14&typ=podstawowy"): (
        TIMETABLE / "podstawowy-2026-09-14.html"
    ).read_text(),
    ("/dziennik/planlekcji", "tydzien=2026-11-09&typ=podstawowy"): (
        TIMETABLE / "podstawowy-2026-11-09.html"
    ).read_text(),
    ("/dziennik/zastepstwa", ""): (
        Path(__file__).parent / "fixtures" / "substitutions" / "zastepstwa.html"
    ).read_text(),
}
MESSAGES = Path(__file__).parent / "fixtures" / "messages"
PAGES |= {
    ("/dziennik/wiadomosci/", ""): (MESSAGES / "odebrane-strona-1.html").read_text(),
    ("/dziennik/wiadomosci/", "odebrane=2&sortuj_typ=desc&sortuj_wg=otrzymano"): (
        MESSAGES / "odebrane-strona-2.html"
    ).read_text(),
    ("/dziennik/wiadomosciwyslane/", ""): (MESSAGES / "wyslane.html").read_text(),
    ("/dziennik/wiadodebrana", "id=10148"): (MESSAGES / "odebrana-4-zalaczniki.html").read_text(),
}
HOMEWORK = Path(__file__).parent / "fixtures" / "homework"
_DETAIL = "/dziennik/wyslijzadanie/"
PAGES |= {
    ("/dziennik/zadaniadomowe", ""): (HOMEWORK / "zadaniadomowe.html").read_text(),
    ("/dziennik/zadaniadomowearchiwalne", ""): (
        HOMEWORK / "zadaniadomowearchiwalne.html"
    ).read_text(),
    (_DETAIL, "id_zadania=10189&o=zadaniadomowe&uczen=10083"): (
        HOMEWORK / "zadanie-zalacznik.html"
    ).read_text(),
    (_DETAIL, "id_zadania=10191&o=zadaniadomowe&strona=1&uczen=10083"): (
        HOMEWORK / "zadanie.html"
    ).read_text(),
}
_ARCHIVE = "/dziennik/sprawdzianyarchiwalne/"
PAGES |= {
    ("/dziennik/sprawdziany", ""): exam_page("sprawdziany.html"),
    (_ARCHIVE, ""): exam_page("archiwum-strona-1.html"),
    (_ARCHIVE, "strona=2&uczen=10083"): exam_page("archiwum-strona-2.html"),
    (_ARCHIVE, "strona=3&uczen=10083"): exam_page("archiwum-strona-3.html"),
}
CALENDAR = Path(__file__).parent / "fixtures" / "calendar"
PAGES[("/dziennik/kalendarz", "")] = (CALENDAR / "kalendarz.html").read_text()
PAGES[("/dziennik/kalendarzklasowy", "")] = (CALENDAR / "kalendarzklasowy.html").read_text()
PAGES[("/dziennik/komunikaty", "")] = (
    Path(__file__).parent / "fixtures" / "announcements" / "komunikaty.html"
).read_text()
PAGES[("/dziennik/zachowanie", "")] = (
    Path(__file__).parent / "fixtures" / "behavior" / "zachowanie.html"
).read_text()
PAGES[("/dziennik/bazaplikow", "")] = (
    Path(__file__).parent / "fixtures" / "files" / "bazaplikow.html"
).read_text()
ROW = re.compile(r"^\d+ \| ")
ROW_DATE = re.compile(r"^\d{4}-\d\d-\d\d\|")


class FakeSession:
    base_url = "https://school.example"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        key = (path, "&".join(f"{k}={v}" for k, v in sorted((params or {}).items())))
        self.calls.append(key)
        if key not in PAGES:
            request = httpx.Request("GET", f"https://school.example{path}?{key[1]}")
            raise httpx.HTTPStatusError("", request=request, response=httpx.Response(404))
        return PAGES[key]


@pytest.fixture(autouse=True)
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSession]:
    store = Store(":memory:")
    session = FakeSession()
    service = Service(session, store, lambda: datetime(2026, 11, 23, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(core, "service", lambda: service)
    yield session
    store.close()


def call(arguments: dict[str, Any], tool: str = "list_grades") -> tuple[bool, str]:
    async def run() -> tuple[bool, str]:
        async with Client(server.mcp) as client:
            result = await client.call_tool(tool, arguments)
            return bool(result.is_error), "\n".join(c.text for c in result.content)  # type: ignore[union-attr]

    return asyncio.run(run())


def test_tools_are_read_only() -> None:
    async def run() -> list[Any]:
        async with Client(server.mcp) as client:
            return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in asyncio.run(run())}
    assert set(tools) == {
        "get_context",
        "get_overview",
        "list_grades",
        "get_attendance",
        "get_timetable",
        "list_messages",
        "get_message",
        "list_homework",
        "get_homework",
        "list_exams",
        "list_calendar",
        "get_calendar_event",
        "list_announcements",
        "list_behavior",
        "list_files",
        "download_attachment",
        "read_attachment",
    }
    for tool in tools.values():
        assert tool.annotations.read_only_hint is True
        assert tool.output_schema is None
    assert "(oceny)" in tools["list_grades"].description
    assert "(frekwencja)" in tools["get_attendance"].description
    assert "(plan lekcji)" in tools["get_timetable"].description
    assert "(wiadomości)" in tools["list_messages"].description
    assert "(zadania domowe)" in tools["list_homework"].description
    assert "(sprawdziany i kartkówki)" in tools["list_exams"].description
    assert "(kalendarz)" in tools["list_calendar"].description
    assert "(komunikaty)" in tools["list_announcements"].description
    assert "(zachowanie)" in tools["list_behavior"].description


def test_default_call_returns_at_most_20_rows() -> None:
    error, text = call({})
    assert not error
    assert len([line for line in text.splitlines() if ROW.match(line)]) == 20
    assert "… 51 more. Narrow the filter or raise limit." in text
    assert text.splitlines()[-1].startswith("as of ")


def test_default_call_fits_token_budget() -> None:
    assert len(call({})[1]) < 3000


def test_subject_filter_narrows_case_insensitively() -> None:
    error, text = call({"subject": "MATEMATYKA"})
    rows = [line for line in text.splitlines() if ROW.match(line)]
    assert not error
    assert len(rows) == 5
    assert all(" | matematyka | " in row for row in rows)
    assert "more." not in text


def test_unknown_subject_names_valid_subjects() -> None:
    error, text = call({"subject": "matma"})
    assert error
    assert 'Unknown subject "matma"' in text
    assert "matematyka" in text and "wychowanie fizyczne" in text


def test_output_contains_no_raw_details() -> None:
    _, text = call({"limit": 100})
    for raw in ("Wpisano", "Wartość oceny", "Liczona do średniej", "Wpisał(a)"):
        assert raw not in text


def test_date_filter_is_inclusive() -> None:
    _, text = call({"from_": "2026-10-05", "to": "2026-10-05", "limit": 100})
    rows = [line for line in text.splitlines() if ROW.match(line)]
    assert rows and all(" | 2026-10-05 | " in row for row in rows)


def test_bad_inputs_say_what_to_change() -> None:
    for arguments, hint in (
        ({"limit": 0}, "limit"),
        ({"from_": "5.10.2026"}, "ISO"),
        ({"final_only": True, "from_": "2026-10-05"}, "final_only"),
    ):
        error, text = call(arguments)
        assert error and hint in text, arguments


def test_final_only_on_fixture_without_values() -> None:
    error, text = call({"final_only": True})
    assert not error
    assert text.splitlines()[0] == "Nothing matches the filters."


def test_subject_without_grades_matches_nothing() -> None:
    error, text = call({"subject": "Zajęcia z wychowawcą"})
    assert not error
    assert text.splitlines()[0] == "Nothing matches the filters."


def test_final_only_subject_reads_only_the_final_page(session: FakeSession) -> None:
    error, text = call({"final_only": True, "subject": "zajęcia z wychowawcą"})
    assert not error and text.startswith("Nothing matches the filters.")
    assert session.calls == [("/mobile/oceny", "koncowe=true")]
    error, text = call({"final_only": True, "subject": "matma"})
    assert error and "zajęcia z wychowawcą" in text


def test_rejected_term_names_the_argument() -> None:
    error, text = call({"term": 9})
    assert error
    assert "term=9" in text and "HTTP 404" in text


def attendance(arguments: dict[str, Any]) -> tuple[bool, str]:
    return call(arguments, "get_attendance")


SEPT = {"from_": "2026-09-14", "to": "2026-09-20"}
SUMMARY = "Summary (whole year): 69.11% | present 220, late 6, excused 101 | of 327"


def test_attendance_default_is_the_current_week_with_a_summary_line() -> None:
    error, text = attendance({})
    assert not error
    assert text.splitlines()[0] == SUMMARY
    assert text.splitlines()[1].startswith("Summary (term 1, I okres): ")
    assert text.splitlines()[2].startswith("Summary (term 2, II okres): ")
    assert text.splitlines()[3] == "Nothing matches the filters."


def test_attendance_shows_at_most_20_rows_and_a_footer() -> None:
    error, text = attendance(SEPT)
    lines = text.splitlines()
    assert not error and lines[0] == SUMMARY
    assert len([line for line in lines if ROW_DATE.match(line)]) == 20
    assert "… 14 more. Narrow the filter or raise limit." in text
    assert lines[-1].startswith("as of ")
    assert len(text) < 2500


def test_attendance_newest_first_with_status_and_label() -> None:
    _, text = attendance(SEPT)
    first = next(line for line in text.splitlines() if ROW_DATE.match(line))
    assert first.startswith("2026-09-18|")  # Friday, from the second table
    assert first.count(" | ") == 4 and first.endswith("| present | obecność")


def test_attendance_status_filter_narrows_and_unknown_lists_valid() -> None:
    error, text = attendance({**SEPT, "status": "PRESENT"})
    rows = [line for line in text.splitlines() if ROW_DATE.match(line)]
    assert not error and len(rows) == 13 and all("| present |" in r for r in rows)
    error, text = attendance({**SEPT, "status": "late"})
    assert not error and text.splitlines()[3] == "Nothing matches the filters."
    error, text = attendance({"status": "sick"})
    assert error and "absent, excused, exempt, late, present, unknown" in text


def test_attendance_subject_filter_uses_the_summary_line_of_that_subject() -> None:
    error, text = attendance({**SEPT, "subject": "FIZYKA"})
    rows = [line for line in text.splitlines() if ROW_DATE.match(line)]
    assert not error and rows and all("| fizyka |" in r for r in rows)
    assert text.splitlines()[0].startswith("Summary fizyka (whole year): ")
    assert text.splitlines()[1].startswith("Summary fizyka (term 1, I okres): ")
    error, text = attendance({"subject": "matma"})
    assert error and 'Unknown subject "matma"' in text and "matematyka" in text


def test_attendance_date_filter_is_inclusive_within_the_week() -> None:
    _, text = attendance({"from_": "2026-09-15", "to": "2026-09-15"})
    rows = [line for line in text.splitlines() if ROW_DATE.match(line)]
    assert rows == [] or all(r.startswith("2026-09-15|") for r in rows)


def test_range_over_26_weeks_is_rejected_with_hint_through_the_tool(session: FakeSession) -> None:
    error, text = attendance({"from_": "2026-09-14", "to": "2027-04-30"})
    assert error and "at most 26" in text and "Narrow from_ and to" in text
    assert session.calls == []


def test_attendance_bad_inputs_say_what_to_change() -> None:
    for arguments, hint in (({"limit": 0}, "limit"), ({"from_": "5.10.2026"}, "ISO")):
        error, text = attendance(arguments)
        assert error and hint in text, arguments


def test_attendance_default_call_is_this_weeks_rows_under_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(":memory:")
    thursday = Service(FakeSession(), store, lambda: datetime(2026, 9, 17, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(core, "service", lambda: thursday)
    error, text = attendance({})
    store.close()
    lines = text.splitlines()
    rows = [line for line in lines if ROW_DATE.match(line)]
    assert not error and lines[0] == SUMMARY
    assert 0 < len(rows) <= 20 and len(text) < 2500
    dates = {r[:10] for r in rows}
    assert all("2026-09-14" <= d <= "2026-09-20" for d in dates)
    assert any(d < "2026-09-17" for d in dates)


def timetable(arguments: dict[str, Any]) -> tuple[bool, str]:
    return call(arguments, "get_timetable")


def test_timetable_week_has_one_row_per_lesson_under_budget(session: FakeSession) -> None:
    error, text = timetable({"week": "2026-09-16"})
    lines = text.splitlines()
    assert not error and len(lines) == 35 and lines[-1].startswith("as of ")
    assert lines[0].startswith("2026-09-14|0 | 07:10-07:55 | pracownia podstaw programowania | ")
    assert len(text) < 3500
    assert any(line.endswith(" | substitution") for line in lines)
    assert ("/dziennik/zastepstwa", "") in session.calls


def test_timetable_one_day_and_cancelled_lessons() -> None:
    error, text = timetable({"date": "2026-11-12", "include_substitutions": False})
    rows = text.splitlines()[:-1]
    assert not error and rows and all(r.startswith("2026-11-12|") for r in rows)
    assert all(r.endswith(" | cancelled") for r in rows)


def test_timetable_free_day_has_no_rows() -> None:
    error, text = timetable({"date": "2026-11-11"})
    assert not error and text.startswith("Nothing matches the filters.")


def test_timetable_without_substitutions_skips_their_page(session: FakeSession) -> None:
    timetable({"date": "2026-11-12", "include_substitutions": False})
    assert ("/dziennik/zastepstwa", "") not in session.calls


def test_timetable_bad_inputs_say_what_to_change() -> None:
    for arguments, hint in (
        ({"date": "2026-11-12", "week": "2026-11-12"}, "not both"),
        ({"date": "12.11.2026"}, "ISO"),
        ({"week": "2020-01-01"}, "from 2026-08-31"),
    ):
        error, text = timetable(arguments)
        assert error and hint in text, arguments


def shifted_week(html: str) -> str:
    """The September fixture moved one week on, as the school would serve the next Monday."""
    html = html.replace('selected="selected" value="2026-09-14"', 'value="2026-09-14"')
    html = html.replace('value="2026-09-21"', 'selected="selected" value="2026-09-21"')
    return re.sub(
        r'title="(\d+) września 2026"', lambda m: f'title="{int(m[1]) + 7} września 2026"', html
    )


@pytest.mark.parametrize(
    ("now", "first_day"),
    [
        (datetime(2026, 9, 19, 9, 0, tzinfo=UTC), "2026-09-21"),
        (datetime(2026, 9, 14, 9, 0, tzinfo=UTC), "2026-09-14"),
    ],
)
def test_no_arguments_picks_next_school_day_on_weekend(
    monkeypatch: pytest.MonkeyPatch, now: datetime, first_day: str
) -> None:
    pages = dict(PAGES)
    pages[("/dziennik/planlekcji", "typ=podstawowy")] = pages[
        ("/dziennik/planlekcji", "tydzien=2026-09-14&typ=podstawowy")
    ]
    pages[("/dziennik/planlekcji", "tydzien=2026-09-21&typ=podstawowy")] = shifted_week(
        pages[("/dziennik/planlekcji", "tydzien=2026-09-14&typ=podstawowy")]
    )
    monkeypatch.setattr(sys.modules[__name__], "PAGES", pages)
    store = Store(":memory:")
    monkeypatch.setattr(core, "service", lambda: Service(FakeSession(), store, lambda: now))
    error, text = timetable({})
    store.close()
    rows = text.splitlines()[:-1]
    assert not error and rows and all(r.startswith(f"{first_day}|") for r in rows)


def messages(arguments: dict[str, Any]) -> tuple[bool, str]:
    return call(arguments, "list_messages")


def test_messages_default_is_one_page_under_budget(session: FakeSession) -> None:
    error, text = messages({})
    rows = [line for line in text.splitlines() if ROW.match(line)]
    assert not error and len(rows) == 20 and len(text) < 2500
    assert session.calls == [("/dziennik/wiadomosci/", "")]
    assert text.splitlines()[-1].startswith("as of ")


def test_messages_sent_folder_and_unknown_folder() -> None:
    error, text = messages({"folder": "SENT"})
    assert not error and "Osoba106 Osoba107" in text
    error, text = messages({"folder": "trash"})
    assert error and "inbox, sent" in text
    error, text = messages({"folder": "sent", "unread_only": True})
    assert error and "unread_only" in text


def test_messages_filters_search_the_fetched_pages(
    session: FakeSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(core.service(), "MAX_MESSAGE_PAGES", 2)  # no page 3 fixture
    error, text = messages({"query": "OSOBA91"})
    rows = [line for line in text.splitlines() if ROW.match(line)]
    assert not error and rows and all("osoba91" in r.lower() for r in rows)
    assert len(session.calls) == 2  # a search reads every page it may
    error, text = messages({"sender": "nobody"})
    assert not error and text.startswith("Nothing matches the filters.")
    error, text = messages({"unread_only": True})
    assert not error and text.startswith("Nothing matches the filters.")


def endless_inbox(monkeypatch: pytest.MonkeyPatch, last: int | None = None) -> FakeSession:
    """Every inbox page links to the next one, up to page `last` when given."""
    page = PAGES[("/dziennik/wiadomosci/", "")]

    class Endless(FakeSession):
        def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
            self.calls.append((path, ""))
            number = int((params or {}).get("odebrane", 1))
            html = page.replace("odebrane=2", f"odebrane={number + 1}")
            if number == last:
                html = re.sub(r"<a[^>]*odebrane=\d+[^>]*>", "<span>", page)
            return html

    session = Endless()
    store = Store(":memory:")
    service = Service(session, store, lambda: datetime(2026, 11, 23, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(core, "service", lambda: service)
    return session


def test_page_cap_is_reported_before_the_freshness_line(monkeypatch: pytest.MonkeyPatch) -> None:
    session = endless_inbox(monkeypatch)
    _, text = messages({"query": "zzz"})
    lines = text.splitlines()
    assert len(session.calls) == 10
    assert lines[-2] == "The search covered only the newest 200 messages."
    assert lines[-1].startswith("as of ")
    _, text = messages({})
    assert "covered only" not in text


def test_no_cap_note_when_the_last_page_has_no_next(monkeypatch: pytest.MonkeyPatch) -> None:
    session = endless_inbox(monkeypatch, last=10)
    _, text = messages({"query": "zzz"})
    assert len(session.calls) == 10 and "covered only" not in text


def test_limit_decides_how_many_pages_are_fetched(session: FakeSession) -> None:
    messages({"limit": 20})
    assert len(session.calls) == 1
    messages({"limit": 21, "refresh": True})
    assert len(session.calls) == 3  # one more request for page 2


def test_messages_bad_inputs_say_what_to_change() -> None:
    error, text = messages({"from_": "5.10.2026"})
    assert error and "ISO" in text


def test_body_is_truncated_with_notice() -> None:
    error, text = call({"id": "10148", "max_chars": 100}, "get_message")
    assert not error and "… truncated, " in text and "more characters. Raise max_chars." in text
    assert len(text) < 800
    full = len(_full_body()) - 100
    assert f"… truncated, {full} more characters." in text


def test_get_message_lists_attachment_ids_and_only_the_page_link() -> None:
    error, text = call({"id": "10148"}, "get_message")
    assert not error and "att:message:inbox-10148:0" in text and "att:message:inbox-10148:3" in text
    assert "zalacznik" not in text and "http://" not in text
    page = "Page in mobiDziennik (sign-in needed): https://school.example/dziennik/wiadodebrana"
    assert text.count("school.example") == 1 and f"{page}?id=10148" in text
    assert "truncated" not in text


def test_get_message_unknown_id_suggests_list_messages() -> None:
    error, text = call({"id": "999"}, "get_message")
    assert error and "list_messages" in text
    error, text = call({"id": "10148", "folder": "trash"}, "get_message")
    assert error and "inbox, sent" in text


def _full_body() -> str:
    return (
        call({"id": "10148", "max_chars": 100000}, "get_message")[1]
        .split("\n\n", 1)[1]
        .split("\nAttachment", 1)[0]
    )


def test_homework_lists_upcoming_first_then_the_past_newest_first() -> None:
    error, text = call({"include_archived": True}, "list_homework")
    ids = [line.split(" | ")[0] for line in text.splitlines() if ROW.match(line)]
    assert not error
    # Today is 2026-11-23: all are past, so newest due date first.
    assert ids[:3] == ["10190", "10189", "10191"]
    assert len(text) < 2500


def test_homework_default_skips_the_archive_and_filters_narrow() -> None:
    _, text = call({}, "list_homework")
    assert len([line for line in text.splitlines() if ROW.match(line)]) == 2
    _, text = call({"subject": "J. NIEMIECKI"}, "list_homework")
    assert "include_archived" in text  # a subject that may live only in the archive
    _, text = call(
        {"subject": "Język angielski zawodowy", "include_archived": True}, "list_homework"
    )
    assert len([line for line in text.splitlines() if ROW.match(line)]) == 4
    _, text = call({"due_from": "2026-11-12", "due_to": "2026-11-12"}, "list_homework")
    assert text.startswith("10189 | ")
    error, text = call({"subject": "x"}, "list_homework")
    assert error and "Unknown subject" in text


def test_get_homework_shows_text_answers_and_attachment_ids() -> None:
    call({"include_archived": True}, "list_homework")
    error, text = call({"id": "10191"}, "get_homework")
    assert not error
    assert "Tekst275 z 3" in text and "Answer 1" in text and "2." in text
    assert text.splitlines()[1].count(" | ") == 3 and "10191" not in text.splitlines()[1]
    error, text = call({"id": "10189", "max_chars": 5}, "get_homework")
    assert "Attachment att:homework:10189:0 | " in text
    assert "truncated" in text and text.count("https://") == 1  # only the page link
    assert "https://school.example/dziennik/wyslijzadanie/?id_zadania=10189" in text
    error, text = call({"id": "1"}, "get_homework")
    assert error and "list_homework" in text


def exam_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if re.match(r"^\d{4}-\d\d-\d\d \| ", line)]


def test_default_range_starts_today() -> None:
    error, text = call({}, "list_exams")
    assert not error
    # Today is 2026-11-23: the 19th and 20th are past; soonest first.
    days = [line[:10] for line in exam_rows(text)]
    assert days == ["2026-11-23", "2026-11-26"]
    assert len(text) < 2000


def test_exams_archive_filters_and_unknown_subject() -> None:
    _, text = call({"include_archived": True, "from_": "2026-01-01", "limit": 100}, "list_exams")
    assert len(exam_rows(text)) == 30
    assert exam_rows(text) == sorted(exam_rows(text))
    _, text = call(
        {"from_": "2026-11-20", "to": "2026-11-20", "subject": "INFORMATYKA"}, "list_exams"
    )
    assert len(exam_rows(text)) == 1 and "kartkówka" in text
    error, text = call({"subject": "x"}, "list_exams")
    assert error and "Unknown subject" in text


def calendar_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if re.match(r"^\d+ \| \d{4}-", line)]


def test_default_range_is_next_14_days(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store(":memory:")
    service = Service(FakeSession(), store, lambda: datetime(2026, 11, 1, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(core, "service", lambda: service)
    _, text = call({}, "list_calendar")
    # 1 Nov, 11 Nov and the 12-13 Nov range; 22 Dec is outside the window.
    assert [line.split(" | ")[0] for line in calendar_rows(text)] == ["10209", "10210", "10211"]
    _, text = call({"from_": "2026-11-13", "to": "2026-11-13"}, "list_calendar")
    assert [line.split(" | ")[0] for line in calendar_rows(text)] == ["10211"]  # overlaps
    # 14 days, inclusive: from 9 Dec the 22nd (today+13) is in and the 23rd (today+14) is out.
    service._clock = lambda: datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
    _, text = call({"refresh": True}, "list_calendar")
    assert [line.split(" | ")[0] for line in calendar_rows(text)] == ["10212"]
    store.close()


def test_calendar_filters_and_size() -> None:
    _, text = call({"from_": "2026-09-01", "to": "2027-12-31", "limit": 100}, "list_calendar")
    assert len(calendar_rows(text)) == 26
    assert text.count("https://") == 1
    assert "https://school.example/dziennik/kalendarz" in text
    _, text = call({"from_": "2026-09-01", "to": "2027-12-31"}, "list_calendar")
    assert len(calendar_rows(text)) == 20 and "more" in text and len(text) < 2500
    _, text = call({}, "list_calendar")
    assert len(text) < 2500
    wide = {"from_": "2026-09-01", "to": "2027-12-31"}
    _, text = call({**wide, "kind": "DZIEŃ WOLNY"}, "list_calendar")
    assert calendar_rows(text) and all("dzień wolny" in r for r in calendar_rows(text))
    error, text = call({"kind": "nope"}, "list_calendar")
    assert error and "Unknown kind" in text


def test_get_calendar_event_needs_a_listed_event() -> None:
    error, text = call({"id": "1"}, "get_calendar_event")
    assert error and "list_calendar" in text


def test_behavior_lists_the_note_and_filters_by_kind() -> None:
    error, text = call({}, "list_behavior")
    assert not error and "2026-10-01 | pozytywna | points 20 | Tekst358 | Tekst356." in text
    assert len(text) < 2500
    _, text = call({"kind": "POSITIVE"}, "list_behavior")
    assert "pozytywna" in text
    _, text = call({"kind": "negative"}, "list_behavior")
    assert text.startswith("Nothing matches")
    _, text = call({"from_": "2026-10-02"}, "list_behavior")
    assert text.startswith("Nothing matches")
    error, text = call({"kind": "nope"}, "list_behavior")
    assert error and "positive" in text


def test_empty_announcements_say_nothing_matches() -> None:
    error, text = call({}, "list_announcements")
    assert not error and text.startswith("Nothing matches") and len(text) < 2500


def test_announcement_preview_is_cut_at_120_chars() -> None:
    from mobidziennik.models import Announcement
    from mobidziennik.render import announcement_line

    line = announcement_line(Announcement(title="T", body_text="x" * 300))
    assert line == "- | - | T | " + "x" * 119 + "…"


def test_preview_joins_lines() -> None:
    from mobidziennik.models import Announcement
    from mobidziennik.render import announcement_line

    assert announcement_line(Announcement(title="T", body_text="a\nb")).endswith("| a b")


def test_library_and_known_attachments_are_listed_together(session: FakeSession) -> None:
    from mobidziennik.models import Attachment

    core.service().register_attachments("message", "inbox-7", [Attachment(filename="Note.pdf")])
    error, text = call({}, "list_files")
    assert not error and len(text) < 2500
    assert "att:message:inbox-7:0 | Note.pdf | - | message" in text
    assert "att:library:10239:0 | " in text and text.count(" | library") == 5


def test_query_matches_name_case_insensitively() -> None:
    error, text = call({"query": "TEKST368"}, "list_files")
    assert not error and text.count("att:") == 1 and "att:library:10240:0" in text


def test_no_download_request_is_made_by_listing(session: FakeSession) -> None:
    call({}, "list_files")
    assert session.calls == [("/dziennik/bazaplikow", "")]


def test_removed_library_file_disappears_on_refresh(session: FakeSession) -> None:
    key = ("/dziennik/bazaplikow", "")
    page = PAGES[key]
    row = re.search(r'<tr[^>]*rel="10240".*?</tr>', page, re.DOTALL)
    assert row
    PAGES[key] = page.replace(row.group(0), "")
    try:
        _, text = call({"refresh": True}, "list_files")
    finally:
        PAGES[key] = page
    assert "att:library:10240:0" not in text and "att:library:10239:0" in text


def test_message_attachments_come_before_library(session: FakeSession) -> None:
    from mobidziennik.models import Attachment

    core.service().register_attachments("message", "z", [Attachment(filename="Note.pdf")])
    _, text = call({}, "list_files")
    assert text.index("att:message:z:0") < text.index("att:library:")


def test_grades_say_what_each_grade_is_for_and_link_the_page() -> None:
    error, text = call({"limit": 100})
    rows = [line for line in text.splitlines() if ROW.match(line)]
    assert not error and all(row.count(" | ") == 7 for row in rows)
    assert any(row.split(" | ")[6] != "-" for row in rows)
    assert text.splitlines()[-2].endswith(": https://school.example/dziennik/oceny")


def test_grades_show_the_numeric_value_and_a_weighted_average() -> None:
    _, text = call({"limit": 100})
    rows = [line for line in text.splitlines() if ROW.match(line)]
    assert any(re.search(r"\(= \d+(\.\d+)?\)", row.split(" | ")[3]) for row in rows)
    assert re.search(
        r"^Weighted averages \(grades counted\): .+ \d\.\d\d \(\d+\)", text, re.MULTILINE
    )
    _, dated = call({"from_": "2026-09-01"})
    assert "Weighted average" not in dated


def test_average_weighs_values_and_skips_grades_not_counted() -> None:
    def grade(value: str, weight: str, **extra: Any) -> Grade:
        fields = {"source_id": value + weight, "subject": "fizyka", "display_value": value}
        fields |= {"numeric_value": value, "weight": weight, "is_struck_through": False}
        return Grade(**{**fields, "context": "", **extra})

    grades = [
        grade("5", "3"),
        grade("2", "1"),
        grade("1", "9", counts_toward_average=False),
        grade("1", "8", is_struck_through=True),
        grade("1", "0"),
        grade("0", "5"),
    ]
    assert render.average_lines(grades) == ["Weighted averages (grades counted): fizyka 4.25 (2)"]


def test_unknown_layout_is_asked_again_once(session: FakeSession) -> None:
    good = PAGES[("/mobile/oceny", "")]
    answers = iter(["<html><body>try later</body></html>", good])
    session.get = lambda path, params=None: next(answers)  # type: ignore[method-assign]
    error, text = call({})
    assert not error and ROW.match(text)


def test_page_unknown_twice_is_saved_for_diagnosis(session: FakeSession, tmp_path: Path) -> None:
    session.last_page = "<html><body>odd page</body></html>"  # type: ignore[attr-defined]
    session.get = lambda path, params=None: session.last_page  # type: ignore[method-assign]
    core.service()._files = tmp_path / "files"
    error, text = call({})
    saved = tmp_path / "unrecognized" / "list_grades.html"
    assert error and "unknown layout" in text and str(saved) in text
    assert saved.read_text() == "<html><body>odd page</body></html>"


def test_exams_show_the_whole_topic_and_link_the_page() -> None:
    arguments = {"from_": "2026-01-01", "include_archived": True, "limit": 100}
    error, text = call(arguments, "list_exams")
    rows = [line for line in text.splitlines() if ROW_DATE.match(line) or " | " in line]
    assert not error and rows and not any(row.split(" | ")[4].endswith("…") for row in rows)
    assert text.splitlines()[-2].endswith(": https://school.example/dziennik/sprawdziany")


def test_homework_list_links_the_page() -> None:
    _, text = call({}, "list_homework")
    assert text.splitlines()[-2].endswith(": https://school.example/dziennik/zadaniadomowe")


def test_context_lists_a_teacher_once_under_two_name_orders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = core.service()
    (grades, fetched, stale), subjects = svc.grades(None)
    teacher = next(g.teacher for g in grades if g.teacher and " " in g.teacher)
    swapped = " ".join(reversed(teacher.split()))
    twin = grades[0].model_copy(update={"teacher": swapped})
    monkeypatch.setattr(svc, "grades", lambda *_: (([*grades, twin], fetched, stale), subjects))
    _, text = call({}, "get_context")
    line = next(row for row in text.splitlines() if row.startswith("Teachers: "))
    assert (teacher in line) != (swapped in line)


def test_grade_summary_has_one_short_line_per_subject() -> None:
    error, text = call({"summary": True})
    lines = text.splitlines()
    subjects = [line for line in lines if ": " in line and " | " not in line][:-3]
    assert not error and len(subjects) > 3 and not any(ROW.match(line) for line in lines)
    assert any(line.startswith("j. polski: ") and ", " in line for line in lines)
    assert "more." not in text and len(text) < 2500
