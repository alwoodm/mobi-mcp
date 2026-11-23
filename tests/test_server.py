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

FIXTURES = Path(__file__).parent / "fixtures" / "grades"
PAGES = {  # (path, sorted query) -> saved page
    ("/mobile/oceny", ""): (FIXTURES / "mobile-oceny.html").read_text(),
    ("/mobile/oceny", "koncowe=true"): (FIXTURES / "mobile-oceny-koncowe.html").read_text(),
}
ROW = re.compile(r"^\d+ \| ")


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


def call(arguments: dict[str, Any]) -> tuple[bool, str]:
    async def run() -> tuple[bool, str]:
        async with Client(server.mcp) as client:
            result = await client.call_tool("list_grades", arguments)
            return bool(result.is_error), "\n".join(c.text for c in result.content)  # type: ignore[union-attr]

    return asyncio.run(run())


def test_only_list_grades_is_exposed_read_only() -> None:
    async def run() -> list[Any]:
        async with Client(server.mcp) as client:
            return (await client.list_tools()).tools

    [tool] = asyncio.run(run())
    assert tool.name == "list_grades"
    assert tool.annotations.read_only_hint is True
    assert "(oceny)" in tool.description
    assert tool.output_schema is None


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
