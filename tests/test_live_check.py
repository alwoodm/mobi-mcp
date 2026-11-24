"""tools/live_check.py against sanitized fixtures; never a real account or MOBI_* variables."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from mcp import Client

from mobidziennik import server
from mobidziennik.config import Settings
from mobidziennik.errors import MobiError
from tests.test_attachments import pdf_with_text
from tests.test_server import MESSAGES, PAGES
from tests.test_session import LOGIN_PAGE
from tools import live_check

ORIGIN = "https://school.example"
FIXTURES = Path(__file__).parent / "fixtures"
CALENDAR_DETAIL = (FIXTURES / "calendar" / "szczegol-kalendarz.html").read_text()
SETTINGS = Settings(base_url=ORIGIN, login="test-user", password="test-pass", request_delay=0)
# A Thursday in the week the timetable and attendance fixtures cover; event 10211 is that day.
NOW = datetime(2026, 11, 12, 8, 0, tzinfo=UTC)
# The pages test_server.PAGES lacks for a full run: every list's first ID has its detail page.
RUN_PAGES = PAGES | {
    ("/mobile/glowna", ""): (FIXTURES / "context" / "mobile-glowna.html").read_text(),
    # The last inbox page links back only, so the unread search ends there.
    ("/dziennik/wiadomosci/", "odebrane=3&sortuj_typ=desc&sortuj_wg=otrzymano"): (
        MESSAGES / "odebrane-strona-4.html"
    ).read_text(),
    # The widget array gives event 10211 its detail form.
    ("/dziennik/kalendarzklasowy", ""): (
        '<script>x({ events: [{"id": "10211", "title": "t", "start": "2026-11-12",'
        ' "typ": "5", "uczen": "7"}] });</script>'
    ),
}


class School:
    """Fixture pages behind a login form; records every request it receives."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/":
            if request.method == "POST":
                return httpx.Response(302, headers={"location": "/dziennik/"})
            return httpx.Response(200, html=LOGIN_PAGE)
        if path == "/dziennik/":
            return httpx.Response(200, html="<p>start</p>")
        if request.method == "POST":
            return httpx.Response(200, html=CALENDAR_DETAIL)
        if "zalacznik" in request.url.params:
            pdf = pdf_with_text("Plik")
            return httpx.Response(200, content=pdf, headers={"content-type": "application/pdf"})
        query = "&".join(f"{k}={v}" for k, v in sorted(request.url.params.multi_items()))
        page = RUN_PAGES.get((path, query))
        return httpx.Response(200, html=page) if page else httpx.Response(404)


def send(guard: httpx.BaseTransport, method: str, path: str, **kwargs: object) -> None:
    with httpx.Client(transport=guard, base_url=ORIGIN) as client:
        client.request(method, path, **kwargs)  # type: ignore[arg-type]


def test_guard_passes_reads_the_login_and_the_calendar_detail_post() -> None:
    school = School()
    guard = live_check.ReadOnlyGuard(httpx.MockTransport(school), "test-user")
    send(guard, "GET", "/dziennik/oceny")
    send(guard, "POST", "/", data={"login": "test-user", "haslo": "test-pass", "csrf": "x"})
    send(guard, "POST", "/dziennik/ajaxkalendarzklasowy", data={"id": "1"})
    assert [r.method for r in school.requests] == ["GET", "POST", "POST"]
    assert guard.posts == ["login", "/dziennik/ajaxkalendarzklasowy"]
    assert guard.refused == []


@pytest.mark.parametrize(
    ("method", "path", "data"),
    [
        ("POST", "/dziennik/wiadomosci", {"kosz": "1"}),
        # A password form also has `haslo`, but not the account's login: not the login.
        ("POST", "/dziennik/zmienhaslo", {"haslo": "new", "login": "someone-else"}),
        ("DELETE", "/dziennik/wiadomosci", None),
    ],
)
def test_guard_refuses_every_other_write_before_it_is_sent(
    method: str, path: str, data: dict[str, str] | None
) -> None:
    school = School()
    guard = live_check.ReadOnlyGuard(httpx.MockTransport(school), "test-user")
    with pytest.raises(MobiError, match="refused"):
        send(guard, method, path, data=data)
    assert school.requests == []
    assert guard.refused == [f"{method} {path}"]


def run(tmp_path: Path, message_id: str | None) -> tuple[School, str]:
    school = School()
    guard = live_check.ReadOnlyGuard(httpx.MockTransport(school), SETTINGS.login)
    original = server.service
    rows = live_check.live_run(SETTINGS, guard, tmp_path / "data", message_id, lambda: NOW)
    assert server.service is original  # the real service factory is put back
    return school, live_check.report(rows, guard)


def test_run_passes_every_tool_with_counts_and_no_content(tmp_path: Path) -> None:
    school, text = run(tmp_path, None)
    for tool in live_check.TOOLS:
        assert f"| {tool} |" in text
    assert "FAIL" not in text
    assert "Skipped: 1\n" in text and "skipped: no --message-id" in text
    assert "Read-only check: passed (1 login POST, 1 POST to" in text
    posts = [r.url.path for r in school.requests if r.method == "POST"]
    assert posts == ["/", "/dziennik/ajaxkalendarzklasowy"]
    assert not any(r.url.path == "/dziennik/wiadodebrana" for r in school.requests)
    # Placeholders and subjects from the fixture pages: any of them means content leaked.
    for content in ("Osoba", "Tekst", "j. polski", "matematyka"):
        assert content not in text


def test_run_opens_only_the_message_the_owner_names_once(tmp_path: Path) -> None:
    school, text = run(tmp_path, "10148")
    bodies = [r for r in school.requests if r.url.path == "/dziennik/wiadodebrana"]
    assert [r.url.params["id"] for r in bodies] == ["10148"]
    assert "FAIL" not in text and "Skipped: 0\n" in text


def test_each_default_call_fetches_its_own_section(tmp_path: Path) -> None:
    # get_context and get_overview read these sections first; without a refresh the tools'
    # own default calls would be timed as store reads.
    school, _ = run(tmp_path, None)
    keys = [(r.url.path, str(r.url.query, "ascii")) for r in school.requests]
    for key in (
        ("/dziennik/planlekcji", "typ=podstawowy"),
        ("/dziennik/zadaniadomowe", ""),
        ("/dziennik/sprawdziany", ""),
    ):
        assert keys.count(key) == 2, key


def test_report_flags_oversized_default_output_and_failures() -> None:
    guard = live_check.ReadOnlyGuard(httpx.MockTransport(School()), "test-user")
    rows = [
        live_check.Row("list_grades", "default", True, 4001, 0.5),
        live_check.Row("list_grades", "subject", True, 4001, 0.1),
        live_check.Row("list_exams", "default", False, 90, 0.2, "Unknown | layout\nhere"),
    ]
    lines = live_check.report(rows, guard).splitlines()
    assert "| list_grades | default | pass | 4001 | 0.50 | over 4000 |" in lines
    assert "| list_grades | subject | pass | 4001 | 0.10 |  |" in lines
    assert "| list_exams | default | FAIL | 90 | 0.20 | Unknown / layout here |" in lines
    assert "Passed: 2 of 3 calls" in lines


def test_report_says_when_the_read_only_check_failed() -> None:
    guard = live_check.ReadOnlyGuard(httpx.MockTransport(School()), "test-user")
    guard.refused.append("POST /dziennik/wiadomosci")
    assert "Read-only check: FAILED (POST /dziennik/wiadomosci)" in live_check.report([], guard)


def test_error_text_is_cut_to_40_characters_without_the_sdk_prefix() -> None:
    error = "Error executing tool list_exams: " + "x" * 100
    assert live_check.short_error(error) == "x" * 40


@pytest.mark.parametrize(
    ("text", "is_error", "images", "expected"),
    [
        ("Subjects: a, b\nas of now", False, 0, (True, "")),
        ("header", False, 1, (True, "+1 image")),
        ("Error executing tool list_exams: Bad layout", True, 0, (False, "Bad layout")),
        # get_context and get_overview report a broken part inline instead of failing.
        (
            "Student: unavailable (x)\nNew grades: unavailable (y)",
            False,
            0,
            (False, "2 part(s) unavailable"),
        ),
    ],
)
def test_judge_fails_a_call_that_reports_an_unavailable_part(
    text: str, is_error: bool, images: int, expected: tuple[bool, str]
) -> None:
    assert live_check.judge(text, is_error, images) == expected


def test_the_run_covers_every_tool_the_server_has() -> None:
    async def names() -> set[str]:
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert set(live_check.TOOLS) == asyncio.run(names())
