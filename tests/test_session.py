import dataclasses

import httpx
import pytest

from mobidziennik import service
from mobidziennik.client import Session
from mobidziennik.config import Settings
from mobidziennik.errors import MobiError

ORIGIN = "https://school.example"
PASSWORD = "test-password-123"
LOGIN_PAGE = """<form method="post" action="/"><input name="login">
<input name="haslo" type="password"><input type="hidden" name="csrf" value="x"></form>"""


def settings(delay: float = 0) -> Settings:
    return Settings(base_url=ORIGIN, login="test-user", password=PASSWORD, request_delay=delay)


class FakeSchool:
    """Synthetic school: a cookie from the login POST unlocks pages until `expire()`."""

    def __init__(self, accept_password: bool = True) -> None:
        self.accept_password = accept_password
        self.logins = 0
        self.valid_cookie = ""
        self.requests: list[httpx.Request] = []
        self.always_expired = False
        self.login_status = 302
        self.pages: dict[str, str] = {}

    def expire(self) -> None:
        self.valid_cookie = "expired"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/" and request.method == "POST":
            self.logins += 1
            if not self.accept_password:
                return httpx.Response(200, html=LOGIN_PAGE)
            if self.login_status != 302:
                return httpx.Response(self.login_status)
            self.valid_cookie = f"s{self.logins}"
            return httpx.Response(
                302,
                headers={"location": "/dziennik/", "set-cookie": f"sid={self.valid_cookie}"},
            )
        if (
            (self.always_expired and request.url.path != "/dziennik/")
            or request.url.path == "/"
            or f"sid={self.valid_cookie}" not in request.headers.get("cookie", "")
        ):
            return httpx.Response(200, html=LOGIN_PAGE)
        if request.url.path == "/away":
            return httpx.Response(302, headers={"location": "https://other.example/"})
        if request.url.path == "/file":
            return httpx.Response(
                200,
                content=b"%PDF-1",
                headers={
                    "content-type": "application/pdf",
                    "content-disposition": "attachment; filename*=UTF-8''zad%C5%BCanie.pdf",
                },
            )
        page = self.pages.get(request.url.path, f"<p>page {request.url.path}</p>")
        return httpx.Response(200, html=page)


def session_for(school: FakeSchool, **kwargs: object) -> Session:
    return Session(settings(), transport=httpx.MockTransport(school), **kwargs)  # type: ignore[arg-type]


def test_login_happens_once_for_many_requests() -> None:
    school = FakeSchool()
    with session_for(school) as session:
        pages = [session.get("/dziennik/oceny") for _ in range(3)]
    assert school.logins == 1
    assert all("page /dziennik/oceny" in page for page in pages)


def test_login_is_lazy() -> None:
    school = FakeSchool()
    with session_for(school):
        pass
    assert school.requests == []


def test_expired_session_relogins_once_then_succeeds() -> None:
    school = FakeSchool()
    with session_for(school) as session:
        session.get("/a")
        school.expire()
        assert "page /b" in session.get("/b")
    assert school.logins == 2
    assert [r.url.path for r in school.requests].count("/b") == 2


def test_second_login_page_after_relogin_raises() -> None:
    school = FakeSchool()
    school.always_expired = True
    with session_for(school) as session, pytest.raises(MobiError):
        session.get("/a")
    assert school.logins == 2


def test_rejected_login_is_not_retried() -> None:
    school = FakeSchool(accept_password=False)
    with session_for(school) as session:
        for _ in range(3):
            with pytest.raises(MobiError):
                session.get("/a")
    assert school.logins == 1
    assert not [r for r in school.requests if r.url.path == "/a"]


def test_login_post_with_client_error_is_not_retried() -> None:
    school = FakeSchool()
    school.login_status = 403
    with session_for(school) as session:
        for _ in range(3):
            with pytest.raises(MobiError):
                session.get("/a")
    assert school.logins == 1


def test_redirect_outside_origin_is_refused() -> None:
    school = FakeSchool()
    with session_for(school) as session, pytest.raises(MobiError):
        session.get("/away")
    assert all(r.url.host == "school.example" for r in school.requests)


def test_post_form_outside_allow_list_is_refused() -> None:
    school = FakeSchool()
    with session_for(school) as session, pytest.raises(MobiError):
        session.post_form("/dziennik/wiadomosci/skasuj", {"id": "1"})
    assert school.requests == []


def test_post_form_on_allow_list_is_sent_as_form() -> None:
    school = FakeSchool()
    with session_for(school) as session:
        text = session.post_form("/dziennik/ajaxkalendarzklasowy", {"typ": "t", "id": "1"})
    last = school.requests[-1]
    assert "page /dziennik/ajaxkalendarzklasowy" in text
    assert last.method == "POST"
    assert last.content == b"typ=t&id=1"


def test_path_must_start_with_slash() -> None:
    with session_for(FakeSchool()) as session, pytest.raises(MobiError):
        session.get("@other.example/")


def test_get_bytes_returns_content_type_and_file_name() -> None:
    with session_for(FakeSchool()) as session:
        content, content_type, file_name = session.get_bytes("/file", {"id": "1"}, max_bytes=100)
    assert (content, content_type, file_name) == (b"%PDF-1", "application/pdf", "zadżanie.pdf")


def test_password_never_appears_in_exception_text() -> None:
    errors: list[BaseException] = []
    with session_for(FakeSchool(accept_password=False)) as session:
        with pytest.raises(MobiError) as rejected:
            session.get("/a")
        errors.append(rejected.value)

    def broken_login(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(500)
        return httpx.Response(200, html=LOGIN_PAGE)

    with Session(settings(), transport=httpx.MockTransport(broken_login)) as session:
        with pytest.raises(httpx.HTTPError) as failed:
            session.get("/a")
        errors.append(failed.value)
        assert PASSWORD not in repr(session)
    for error in errors:
        assert PASSWORD not in str(error)
        assert PASSWORD not in repr(error)


def test_requests_are_spaced_by_min_delay() -> None:
    now = [100.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    school = FakeSchool()

    def slow_school(request: httpx.Request) -> httpx.Response:
        now[0] += 0.3  # the server takes time to answer; the gap counts from the answer
        return school(request)

    with Session(
        settings(delay=0.5),
        transport=httpx.MockTransport(slow_school),
        clock=lambda: now[0],
        sleep=sleep,
    ) as session:
        session.get("/a")
        now[0] += 0.2
        session.get("/b")
        now[0] += 5
        session.get("/c")
    # login GET, login POST, redirect hop, /a, /b, /c: every network request after the first waits.
    assert len(school.requests) == 6
    assert sleeps == pytest.approx([0.5, 0.5, 0.5, 0.3])


GRADES_PAGE = """<table><tr class="subject"><td>Przedmiot</td><td>
<div class="page-marks-prt-mrk" data-id="7">5</div>
<template><div class="panel-head-title">Oceny - I okres</div><table>
<tr><td><div class="page-marks-prt-subj-mrk" data-id="7">5<sup>1</sup></div></td></tr>
<tr class="rowRolling"><td><p><b>Ocena: 5</b></p></td></tr>
</table></template></td></tr></table>"""


def test_get_grades_fetches_through_session(monkeypatch: pytest.MonkeyPatch) -> None:
    school = FakeSchool()
    school.pages["/mobile/oceny"] = GRADES_PAGE

    def fake_session(s: Settings) -> Session:
        return Session(
            dataclasses.replace(s, request_delay=0), transport=httpx.MockTransport(school)
        )

    monkeypatch.setattr(service, "Session", fake_session)
    result = service.get_grades(ORIGIN, "test-user", PASSWORD)
    assert [(g.subject, g.display_value) for g in result.grades] == [("Przedmiot", "5")]
    assert school.logins == 1
