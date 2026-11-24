from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel, TypeAdapter

from mobidziennik import render
from mobidziennik.models import (
    Announcement,
    Assessment,
    Assignment,
    AttendanceRecord,
    AttendanceSummary,
    BehaviorEntry,
    CalendarEvent,
    ClassificationGrade,
    Grade,
    Message,
    MessageSummary,
    Submission,
    Substitution,
    TimetableEntry,
)
from mobidziennik.models.school import ContextInfo
from mobidziennik.server import core
from mobidziennik.service import Service
from mobidziennik.store import Store
from tests.test_auth import KEY, run, sign_in
from tests.test_server import PAGES, FakeSession

NOW = datetime(2026, 11, 23, 8, 0, tzinfo=UTC)
START_PAGE = (Path(__file__).parent / "fixtures" / "context" / "mobile-glowna.html").read_text()
LISTS = [
    "/context",
    "/grades",
    "/attendance",
    "/timetable",
    "/messages",
    "/homework",
    "/exams",
    "/calendar",
    "/announcements",
    "/behavior",
    "/files",
]
DETAILS = ["/messages/10148", "/homework/10189", "/calendar/{id}"]
WIDE = "from=2026-09-01&to=2027-12-31"


@pytest.fixture(autouse=True)
def svc(monkeypatch: pytest.MonkeyPatch) -> Iterator[Service]:
    monkeypatch.setitem(PAGES, ("/mobile/glowna", ""), START_PAGE)
    store = Store(":memory:")
    service = Service(FakeSession(), store, lambda: NOW)
    monkeypatch.setattr(core, "service", lambda: service)
    yield service
    store.close()


def fetch(*paths: str, method: str = "GET", token: str | None = KEY) -> list[httpx2.Response]:
    responses: list[httpx2.Response] = []

    async def test(http: httpx2.AsyncClient) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        for path in paths:
            responses.append(  # noqa: PERF401 - requests go one at a time
                await http.request(method, f"/api/v1{path}", headers=headers)
            )

    run(test)
    return responses


def get(path: str) -> Any:
    (response,) = fetch(path)
    assert response.status_code == 200, response.text
    return response.json()


def models[T: BaseModel](kind: type[T], items: list[Any]) -> list[T]:
    return TypeAdapter(list[kind]).validate_python(items)  # type: ignore[valid-type]


def same(found: list[Any], expected: list[Any]) -> bool:
    """The same models, in any order."""
    return sorted(m.model_dump_json() for m in found) == sorted(
        m.model_dump_json() for m in expected
    )


def calendar_id() -> str:
    items = get(f"/calendar?{WIDE}&limit=100")["items"]
    return next(e["source_ref"]["source_key"] for e in items if e["source_ref"])


def all_paths() -> list[str]:
    """Every endpoint with arguments the fixtures can answer; lists first, they register IDs."""
    lists = [p + "?week=2026-11-09" if p == "/timetable" else p for p in LISTS]
    return [*lists, *(p.replace("{id}", calendar_id()) for p in DETAILS)]


def test_every_endpoint_needs_a_token_and_works_with_the_api_key() -> None:
    paths = all_paths()
    for token in (None, "wrong", KEY[:-1]):
        for path, response in zip(
            [*paths, "/openapi.json", "/docs", "/nope"],
            fetch(*paths, "/openapi.json", "/docs", "/nope", token=token),
            strict=True,
        ):
            assert response.status_code == 401, path
            assert "www-authenticate" in response.headers
    for path, response in zip(paths, fetch(*paths), strict=True):
        assert response.status_code == 200, (path, response.text)
        assert set(response.json()) >= {"as_of", "stale"}, path


def test_an_issued_oauth_token_works_too() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        _, token, _ = await sign_in(http)
        headers = {"Authorization": f"Bearer {token['access_token']}"}
        response = await http.get("/api/v1/grades", headers=headers)
        assert response.status_code == 200, response.text

    run(test)


def test_writes_are_refused_with_405() -> None:
    paths = all_paths()
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        for path, response in zip(paths, fetch(*paths, method=method), strict=True):
            assert response.status_code == 405, (method, path)


def test_openapi_lists_every_endpoint_as_get_only() -> None:
    spec = get("/openapi.json")
    assert set(spec["paths"]) == {*LISTS, "/messages/{id}", "/homework/{id}", "/calendar/{id}"}
    for path, operations in spec["paths"].items():
        assert set(operations) == {"get"}, path
    assert "read" in spec["paths"]["/messages/{id}"]["get"]["description"]
    assert fetch("/docs")[0].status_code == 200


def test_unknown_layout_is_a_502_with_a_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PAGES, ("/dziennik/komunikaty", ""), "<html><body>x</body></html>")
    (response,) = fetch("/announcements")
    assert response.status_code == 502
    assert response.json()["detail"]


def test_a_week_the_school_does_not_offer_is_a_400() -> None:
    (response,) = fetch("/timetable?week=2030-01-01")
    assert response.status_code == 400
    assert "choose a date" in response.json()["detail"]


def test_an_unknown_id_is_a_404() -> None:
    for path in ("/messages/999999", "/messages/abc", "/homework/999999", "/calendar/nope"):
        (response,) = fetch(path)
        assert response.status_code == 404, (path, response.text)
        assert "valid ID" in response.json()["detail"], path


def test_bad_filter_is_a_400_that_says_what_to_change() -> None:
    (response,) = fetch("/grades?subject=matma")
    assert response.status_code == 400
    assert 'Unknown subject "matma"' in response.json()["detail"]
    (response,) = fetch("/grades?limit=0")
    assert response.status_code == 400 and "limit" in response.json()["detail"]
    (response,) = fetch("/messages?folder=sent&unread_only=true")
    assert response.status_code == 400


def test_context(svc: Service) -> None:
    body = get("/context")
    assert ContextInfo.model_validate(body["item"]) == svc.context()[0][0]
    assert body["stale"] is False
    assert datetime.fromisoformat(body["as_of"]) == NOW


def test_grades(svc: Service) -> None:
    body = get("/grades")
    assert len(body["items"]) == 20 and body["total"] == 71
    body = get("/grades?subject=MATEMATYKA")
    grades = svc.grades()[0][0]
    assert body["total"] == 5
    assert same(models(Grade, body["items"]), [g for g in grades if g.subject == "matematyka"])
    finals = get("/grades?final_only=true")
    assert same(models(ClassificationGrade, finals["items"]), svc.final_grades(None)[0][0])


def test_attendance(svc: Service) -> None:
    body = get("/attendance")
    monday = date(2026, 11, 23)
    records = svc.attendance_range(monday, monday + timedelta(days=6))[0]
    week = [r for r in records if render.within(render.attendance_day(r), monday, None)]
    assert same(models(AttendanceRecord, body["items"]), week[:20])
    assert body["total"] == len(week)
    assert models(AttendanceSummary, body["summaries"])
    late = get("/attendance?status=LATE&from=2026-11-09&to=2026-11-15")["items"]
    assert len(late) == 1 and late[0]["attendance_status"]["kind"] == "late"


def test_timetable(svc: Service) -> None:
    body = get("/timetable?week=2026-11-09")
    assert same(models(TimetableEntry, body["items"]), svc.timetable_week(date(2026, 11, 9))[0])
    assert same(models(Substitution, body["substitutions"]), svc.substitutions()[0])
    assert get("/timetable?week=2026-11-09&include_substitutions=false")["substitutions"] == []


def test_messages(svc: Service) -> None:
    body = get("/messages")
    found = svc.messages("inbox", 1)[0][0]
    assert models(MessageSummary, body["items"]) == found[: len(body["items"])]
    message = get("/messages/10148")
    assert Message.model_validate(message["item"]) == svc.message("10148", "inbox")[0][0]


def test_homework(svc: Service) -> None:
    body = get("/homework")
    tasks = svc.homework(False)[0]
    assert body["total"] == len(tasks)
    assert same(models(Assignment, body["items"]), tasks[:20])
    detail = get("/homework/10189")
    task, answers, _, _ = svc.homework_detail("10189")
    assert Assignment.model_validate(detail["item"]) == task[0]
    assert models(Submission, detail["answers"]) == answers


def test_exams(svc: Service) -> None:
    body = get("/exams")
    upcoming = [e for e in svc.exams(False)[0] if (render.exam_day(e) or date.min) >= NOW.date()]
    assert same(models(Assessment, body["items"]), upcoming[:20])


def test_calendar(svc: Service) -> None:
    body = get(f"/calendar?{WIDE}&limit=100")
    assert body["total"] == 26
    assert same(models(CalendarEvent, body["items"]), svc.calendar()[0])
    id = calendar_id()
    event = get(f"/calendar/{id}")
    assert CalendarEvent.model_validate(event["item"]) == svc.calendar_event(id)[0][0]


def test_announcements(svc: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    from mobidziennik.service import announcements as service_module

    items = [
        Announcement(
            title="Zebranie", body_text="maj", published_at=datetime(2026, 11, 2, tzinfo=UTC)
        ),
        Announcement(
            title="Wycieczka", body_text="czerwiec", published_at=datetime(2026, 11, 9, tzinfo=UTC)
        ),
    ]
    monkeypatch.setattr(service_module, "parse_announcements", lambda html: items)
    body = get(f"/announcements?{WIDE}")
    assert body["total"] == 2
    assert same(models(Announcement, body["items"]), svc.announcements()[0])


def test_behavior(svc: Service) -> None:
    body = get("/behavior")
    assert same(models(BehaviorEntry, body["items"]), svc.behavior()[0])
    assert get("/behavior?kind=negative")["items"] == []


def test_files(svc: Service) -> None:
    body = get("/files")
    library = svc.files()[0][0]
    assert [(f["id"], f["file"]) for f in body["items"]] == [
        (id, file.model_dump(mode="json")) for id, file in library
    ]
