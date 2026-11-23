import asyncio
import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client

from mobidziennik import server
from mobidziennik.service import Service
from mobidziennik.store import Store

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
ROW = re.compile(r"^\d+ \| ")
ROW_DATE = re.compile(r"^\d{4}-\d\d-\d\d\|")


class FakeSession:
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
    monkeypatch.setattr(server, "service", lambda: service)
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
    assert set(tools) == {"list_grades", "get_attendance"}
    for tool in tools.values():
        assert tool.annotations.read_only_hint is True
        assert tool.output_schema is None
    assert "(oceny)" in tools["list_grades"].description
    assert "(frekwencja)" in tools["get_attendance"].description


def test_default_call_returns_at_most_20_rows() -> None:
    error, text = call({})
    assert not error
    assert len([line for line in text.splitlines() if ROW.match(line)]) == 20
    assert "… 51 more. Narrow the filter or raise limit." in text
    assert text.splitlines()[-1].startswith("as of ")


def test_default_call_fits_token_budget() -> None:
    assert len(call({})[1]) < 2500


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
    assert text.splitlines()[1] == "Nothing matches the filters."


def test_attendance_shows_at_most_20_rows_and_a_footer() -> None:
    error, text = attendance(SEPT)
    lines = text.splitlines()
    assert not error and lines[0] == SUMMARY
    assert len([line for line in lines if ROW_DATE.match(line)]) == 20
    assert "… 8 more. Narrow the filter or raise limit." in text
    assert lines[-1].startswith("as of ")
    assert len(text) < 2500


def test_attendance_newest_first_with_status_and_label() -> None:
    _, text = attendance(SEPT)
    first = [line for line in text.splitlines() if ROW_DATE.match(line)][0]
    assert first.startswith("2026-09-17|")
    assert first.count(" | ") == 4 and first.endswith("| present | obecność")


def test_attendance_status_filter_narrows_and_unknown_lists_valid() -> None:
    error, text = attendance({**SEPT, "status": "PRESENT"})
    rows = [line for line in text.splitlines() if ROW_DATE.match(line)]
    assert not error and len(rows) == 7 and all("| present |" in r for r in rows)
    error, text = attendance({**SEPT, "status": "late"})
    assert not error and text.splitlines()[1] == "Nothing matches the filters."
    error, text = attendance({"status": "sick"})
    assert error and "absent, excused, exempt, late, present, unknown" in text


def test_attendance_subject_filter_uses_the_summary_line_of_that_subject() -> None:
    error, text = attendance({**SEPT, "subject": "FIZYKA"})
    rows = [line for line in text.splitlines() if ROW_DATE.match(line)]
    assert not error and rows and all("| fizyka |" in r for r in rows)
    assert text.splitlines()[0].startswith("Summary fizyka (whole year): ")
    error, text = attendance({"subject": "matma"})
    assert error and 'Unknown subject "matma"' in text and "matematyka" in text


def test_attendance_date_filter_is_inclusive_within_the_week() -> None:
    _, text = attendance({"from_": "2026-09-15", "to": "2026-09-15"})
    rows = [line for line in text.splitlines() if ROW_DATE.match(line)]
    assert rows == [] or all(r.startswith("2026-09-15|") for r in rows)


def test_range_over_8_weeks_is_rejected_with_hint_through_the_tool(session: FakeSession) -> None:
    error, text = attendance({"from_": "2026-09-14", "to": "2026-12-31"})
    assert error and "at most 8" in text and "Narrow from_ and to" in text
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
    monkeypatch.setattr(server, "service", lambda: thursday)
    error, text = attendance({})
    store.close()
    lines = text.splitlines()
    rows = [line for line in lines if ROW_DATE.match(line)]
    assert not error and lines[0] == SUMMARY
    assert 0 < len(rows) <= 20 and len(text) < 2500
    dates = {r[:10] for r in rows}
    assert all("2026-09-14" <= d <= "2026-09-20" for d in dates)
    assert any(d < "2026-09-17" for d in dates)
