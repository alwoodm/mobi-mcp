from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from mobidziennik.client import ALLOWED_POST_PATHS
from mobidziennik.config import Settings
from mobidziennik.errors import MobiError
from mobidziennik.models import Grade, MessageSummary
from mobidziennik.parsers.grades import parse_grades
from mobidziennik.service import TTL, Service, open_service
from mobidziennik.store import Store
from tests.test_exams import page as exam_page

FIXTURES = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 11, 23, 8, 0, tzinfo=UTC)
GRADES = parse_grades((FIXTURES / "grades" / "mobile-oceny.html").read_text())


class FakeSession:
    base_url = "https://school.example"

    """Serves saved pages by path and query; counts requests."""

    def __init__(self, pages: Mapping[tuple[str, str], str]) -> None:
        self.pages = dict(pages)
        self.calls: list[tuple[str, str]] = []
        self.posts: list[tuple[str, dict[str, str]]] = []
        self.forms: dict[str, str] = {}

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        key = (path, "&".join(f"{k}={v}" for k, v in sorted((params or {}).items())))
        self.calls.append(key)
        return self.pages[key]

    def post_form(self, path: str, data: Mapping[str, str]) -> str:
        self.posts.append((path, dict(data)))
        return self.forms[path]


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def store() -> Iterator[Store]:
    store = Store(":memory:")
    yield store
    store.close()


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make(store: Store, clock: Clock) -> Service:
    return Service(FakeSession({}), store, clock)


class Fetch:
    def __init__(self, result: list[Grade] | Exception) -> None:
        self.result = result
        self.calls = 0

    def __call__(self) -> list[Grade]:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def cached(service: Service, fetch: Fetch, refresh: bool = False):
    return service._cached(  # pyright: ignore[reportPrivateUsage]
        "grades", "", TTL["grades"], fetch, Grade, lambda g: g.source_id, refresh=refresh
    )


def test_ttl_matches_adr_0002() -> None:
    assert TTL["grades"] == timedelta(minutes=30)
    assert TTL["messages"] == TTL["substitutions"] == TTL["overview"] == timedelta(minutes=5)
    assert TTL["timetable"] == TTL["context"] == TTL["files"] == timedelta(hours=24)


def test_cached_returns_snapshot_within_ttl_without_fetch(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    first = Fetch(GRADES)
    assert cached(service, first) == (GRADES, T0, False)
    clock.now = T0 + timedelta(minutes=29)
    second = Fetch(RuntimeError("must not fetch"))
    assert cached(service, second) == (GRADES, T0, False)
    assert second.calls == 0


def test_cached_saves_records_by_source_id(store: Store, clock: Clock) -> None:
    cached(make(store, clock), Fetch(GRADES[:2]))
    payloads = store.records_first_seen_since("grades", T0 - timedelta(seconds=1))
    stored = [Grade.model_validate_json(p) for p in payloads]
    assert stored == sorted(GRADES[:2], key=lambda g: g.source_id)


def test_cached_refetches_after_ttl(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    cached(service, Fetch(GRADES))
    clock.now = T0 + timedelta(minutes=30)
    fetch = Fetch(GRADES[:1])
    assert cached(service, fetch) == (GRADES[:1], clock.now, False)
    assert fetch.calls == 1


def test_cached_serves_stale_on_network_error(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    cached(service, Fetch(GRADES))
    clock.now = T0 + timedelta(hours=2)
    assert cached(service, Fetch(httpx.ConnectError("down"))) == (GRADES, T0, True)


def status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://school.example/mobile/oceny?semestr=9")
    return httpx.HTTPStatusError(
        "", request=request, response=httpx.Response(code, request=request)
    )


def test_cached_serves_stale_on_server_error(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    cached(service, Fetch(GRADES))
    clock.now = T0 + timedelta(hours=2)
    assert cached(service, Fetch(status_error(503))) == (GRADES, T0, True)


def test_cached_client_error_is_not_served_stale(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    service._cached(  # pyright: ignore[reportPrivateUsage]
        "grades", "term=9", TTL["grades"], Fetch(GRADES), Grade, lambda g: g.source_id
    )
    clock.now = T0 + timedelta(hours=2)
    with pytest.raises(MobiError, match=r"rejected the grades request \(term=9, HTTP 404\)"):
        service._cached(  # pyright: ignore[reportPrivateUsage]
            "grades",
            "term=9",
            TTL["grades"],
            Fetch(status_error(404)),
            Grade,
            lambda g: g.source_id,
        )


def test_cached_network_error_without_snapshot_says_try_later(store: Store, clock: Clock) -> None:
    with pytest.raises(MobiError, match="cannot be reached and nothing is stored yet"):
        cached(make(store, clock), Fetch(httpx.ConnectError("down")))


def test_cached_propagates_layout_error(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    cached(service, Fetch(GRADES))
    clock.now = T0 + timedelta(hours=2)
    with pytest.raises(MobiError):
        cached(service, Fetch(MobiError("layout changed")))


def test_refresh_bypasses_fresh_snapshot(store: Store, clock: Clock) -> None:
    service = make(store, clock)
    cached(service, Fetch(GRADES))
    clock.now = T0 + timedelta(minutes=1)
    fetch = Fetch(GRADES[:1])
    assert cached(service, fetch, refresh=True) == (GRADES[:1], clock.now, False)
    assert fetch.calls == 1


def test_grades_fetch_pages_per_term(store: Store, clock: Clock) -> None:
    page = (FIXTURES / "grades" / "mobile-oceny.html").read_text()
    final = (FIXTURES / "grades" / "mobile-oceny-koncowe.html").read_text()
    session = FakeSession(
        {
            ("/mobile/oceny", ""): page,
            ("/mobile/oceny", "semestr=2"): page,
            ("/mobile/oceny", "koncowe=true&semestr=1"): final,
        }
    )
    service = Service(session, store, clock)
    assert service.grades()[0][0] == GRADES
    assert service.grades(term=2)[0][0] == GRADES
    assert service.grades()[0][0] == GRADES  # cached separately from term 2
    assert service.final_grades(term=1)[0] == ([], T0, False)
    assert session.calls == [
        ("/mobile/oceny", ""),
        ("/mobile/oceny", "semestr=2"),
        ("/mobile/oceny", "koncowe=true&semestr=1"),
    ]


def test_grades_and_their_subjects_come_from_one_request(store: Store, clock: Clock) -> None:
    page = (FIXTURES / "grades" / "mobile-oceny.html").read_text()
    session = FakeSession({("/mobile/oceny", ""): page})
    service = Service(session, store, clock)
    (grades, _, _), subjects = service.grades(refresh=True)
    assert grades == GRADES
    assert len(subjects) == 18 and "zajęcia z wychowawcą" in subjects
    assert service.grades()[1] == subjects  # served from the store
    assert session.calls == [("/mobile/oceny", "")]


def test_unreachable_school_is_tried_once_per_call(store: Store, clock: Clock) -> None:
    page = (FIXTURES / "grades" / "mobile-oceny.html").read_text()

    class GoesDown(FakeSession):
        down = False

        def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
            if self.down:
                self.calls.append((path, "down"))
                raise httpx.ConnectError("down")
            return super().get(path, params)

    session = GoesDown({("/mobile/oceny", ""): page})
    service = Service(session, store, clock)
    service.grades()
    session.down, clock.now = True, T0 + timedelta(hours=2)
    (grades, fetched_at, stale), subjects = service.grades()
    assert (grades, fetched_at, stale) == (GRADES, T0, True)
    assert len(subjects) == 18
    assert session.calls == [("/mobile/oceny", ""), ("/mobile/oceny", "down")]


def test_open_service_uses_the_data_dir(tmp_path: Path) -> None:
    settings = Settings(
        base_url="https://school.example", login="x", password="y", data_dir=tmp_path
    )
    service = open_service(settings)
    assert (tmp_path / "mobi.sqlite").exists()
    service._store.close()  # pyright: ignore[reportPrivateUsage]
    service._session.close()  # pyright: ignore[reportPrivateUsage]


def week_page(monday: date) -> str:
    """The empty future week page, with `monday` selected."""
    html = (FIXTURES / "attendance" / "tydzien-2026-11-23.html").read_text()
    return html.replace(' selected=""', "").replace(
        f'value="{monday}"', f'selected="" value="{monday}"', 1
    )


def attendance_pages() -> dict[tuple[str, str], str]:
    folder = FIXTURES / "attendance"
    return {
        ("/dziennik/statystykafrekwencji", ""): (folder / "statystyka.html").read_text(),
        ("/dziennik/frekwencja", "data_poniedzialek=2026-09-14"): (
            folder / "tydzien-2026-09-14.html"
        ).read_text(),
        ("/dziennik/frekwencja", "data_poniedzialek=2026-11-09"): (
            folder / "tydzien-2026-11-09.html"
        ).read_text(),
    }


def test_attendance_fetches_pages_per_week(store: Store, clock: Clock) -> None:
    session = FakeSession(attendance_pages())
    service = Service(session, store, clock)
    assert len(service.attendance_summary()[0]) == 3 * 21  # I okres, II okres, Cały rok
    assert len(store.records("attendance_summary")) == 3 * 21
    sept, _, _ = service.attendance_range(date(2026, 9, 16), date(2026, 9, 16))
    assert len(sept) == 34
    nov, _, _ = service.attendance_range(date(2026, 11, 9), date(2026, 11, 15))
    assert len(nov) == 13
    assert service.attendance_range(date(2026, 9, 14), date(2026, 9, 20))[0] == sept  # cached
    assert session.calls == [
        ("/dziennik/statystykafrekwencji", ""),
        ("/dziennik/frekwencja", "data_poniedzialek=2026-09-14"),
        ("/dziennik/frekwencja", "data_poniedzialek=2026-11-09"),
    ]


def test_range_over_26_weeks_is_rejected_with_hint(store: Store, clock: Clock) -> None:
    mondays = [date(2026, 9, 14) + timedelta(weeks=n) for n in range(27)]
    session = FakeSession(
        {("/dziennik/frekwencja", f"data_poniedzialek={m}"): week_page(m) for m in mondays}
    )
    service = Service(session, store, clock)
    with pytest.raises(MobiError, match=r"27 weeks.*at most 26.*Narrow from_ and to"):
        service.attendance_range(mondays[0], mondays[-1] + timedelta(days=6))
    assert session.calls == []
    assert service.attendance_range(mondays[0], mondays[-2] + timedelta(days=6))[0] == []
    assert len(session.calls) == 26


def test_page_of_another_week_is_an_error(store: Store, clock: Clock) -> None:
    pages = {("/dziennik/frekwencja", "data_poniedzialek=2026-11-02"): week_page(date(2026, 11, 9))}
    service = Service(FakeSession(pages), store, clock)
    with pytest.raises(MobiError, match="2026-11-09 instead of 2026-11-02"):
        service.attendance_week(date(2026, 11, 2))


def test_timetable_fetches_options_then_the_week_and_caches_both(
    store: Store, clock: Clock
) -> None:
    page = (FIXTURES / "timetable" / "podstawowy-2026-11-09.html").read_text()
    other = (FIXTURES / "timetable" / "podstawowy-2026-09-14.html").read_text()
    session = FakeSession(
        {
            ("/dziennik/planlekcji", "typ=podstawowy"): page,
            ("/dziennik/planlekcji", "tydzien=2026-09-14&typ=podstawowy"): other,
        }
    )
    service = Service(session, store, clock)
    entries, _, stale = service.timetable_week(date(2026, 9, 16))
    assert len(entries) == 34 and not stale
    assert [c[1] for c in session.calls] == ["typ=podstawowy", "tydzien=2026-09-14&typ=podstawowy"]
    service.timetable_week(date(2026, 9, 17))
    assert len(session.calls) == 2
    clock.now += TTL["timetable"] + timedelta(minutes=1)
    service.timetable_week(date(2026, 9, 17))
    assert len(session.calls) == 4


def test_timetable_day_outside_the_offered_weeks_is_an_error(store: Store, clock: Clock) -> None:
    page = (FIXTURES / "timetable" / "podstawowy-2026-11-09.html").read_text()
    service = Service(FakeSession({("/dziennik/planlekcji", "typ=podstawowy"): page}), store, clock)
    with pytest.raises(MobiError, match=r"from 2026-08-31 to 2027-06-27"):
        service.timetable_week(date(2026, 7, 1))


def test_timetable_week_the_school_did_not_return_is_an_error(store: Store, clock: Clock) -> None:
    page = (FIXTURES / "timetable" / "podstawowy-2026-11-09.html").read_text()
    session = FakeSession(
        {
            ("/dziennik/planlekcji", "typ=podstawowy"): page,
            ("/dziennik/planlekcji", "tydzien=2026-11-16&typ=podstawowy"): page,
        }
    )
    with pytest.raises(MobiError, match="instead of 2026-11-16"):
        Service(session, store, clock).timetable_week(date(2026, 11, 16))


def test_substitutions_use_the_five_minute_ttl(store: Store, clock: Clock) -> None:
    page = (FIXTURES / "substitutions" / "zastepstwa.html").read_text()
    session = FakeSession({("/dziennik/zastepstwa", ""): page})
    service = Service(session, store, clock)
    assert service.substitutions()[0] == []
    clock.now += timedelta(minutes=4)
    service.substitutions()
    assert len(session.calls) == 1
    clock.now += timedelta(minutes=2)
    service.substitutions()
    assert len(session.calls) == 2


def test_timetable_default_page_of_the_requested_week_is_not_fetched_twice(
    store: Store, clock: Clock
) -> None:
    page = (FIXTURES / "timetable" / "podstawowy-2026-11-09.html").read_text()
    session = FakeSession({("/dziennik/planlekcji", "typ=podstawowy"): page})
    entries, _, _ = Service(session, store, clock).timetable_week(date(2026, 11, 10))
    assert len(entries) == 27 and len(session.calls) == 1


MESSAGES = FIXTURES / "messages"
INBOX = "/dziennik/wiadomosci/"
NEXT = "odebrane=2&sortuj_typ=desc&sortuj_wg=otrzymano"


def inbox_session() -> FakeSession:
    return FakeSession(
        {
            (INBOX, ""): (MESSAGES / "odebrane-strona-1.html").read_text(),
            (INBOX, NEXT): (MESSAGES / "odebrane-strona-2.html").read_text(),
        }
    )


def test_messages_follow_the_page_link_and_cache_per_scope(store: Store, clock: Clock) -> None:
    session = inbox_session()
    service = Service(session, store, clock)
    assert len(service.messages("inbox", 2)[0][0]) == 40
    assert session.calls == [(INBOX, ""), (INBOX, NEXT)]
    service.messages("inbox", 2)
    assert len(session.calls) == 2
    clock.now += timedelta(minutes=6)
    service.messages("inbox", 2)
    assert len(session.calls) == 4


def test_messages_stop_when_there_is_no_next_page(store: Store, clock: Clock) -> None:
    page = (MESSAGES / "wyslane.html").read_text()
    session = FakeSession({("/dziennik/wiadomosciwyslane/", ""): page})
    (messages, _, _), capped = Service(session, store, clock).messages("sent", 10)
    assert messages and len(session.calls) == 1 and not capped


def test_listing_requests_only_list_urls(store: Store, clock: Clock) -> None:
    session = inbox_session()
    Service(session, store, clock).messages("inbox", 2)
    assert {path for path, _ in session.calls} == {INBOX}
    assert not any("wiadodebrana" in path for path, _ in session.calls)


class EndlessInbox:
    """Every inbox page links to the next one."""

    def __init__(self) -> None:
        self.page = (MESSAGES / "odebrane-strona-1.html").read_text()
        self.calls: list[tuple[str, str]] = []

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        self.calls.append((path, "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))))
        number = int((params or {}).get("odebrane", 1))
        return self.page.replace("odebrane=2", f"odebrane={number + 1}")


def test_message_pages_are_capped_at_ten_and_flagged(store: Store, clock: Clock) -> None:
    session = EndlessInbox()
    (found, _, _), capped = Service(session, store, clock).messages("inbox", 99)  # type: ignore[arg-type]
    assert len(session.calls) == 10 and len(found) == 200 and capped


def test_a_remaining_next_link_after_the_last_requested_page_is_flagged(
    store: Store, clock: Clock
) -> None:
    session = inbox_session()
    _, capped = Service(session, store, clock).messages("inbox", 2)
    assert capped  # page 2 still links to page 3


@pytest.mark.parametrize(
    "query", ["kosz=1", "odebrane=2&skasuj=5", "odebrane=1", "odebrane=x", "odebrane=2&odebrane=3"]
)
def test_a_next_link_with_unexpected_query_is_refused(
    store: Store, clock: Clock, query: str
) -> None:
    html = (
        (MESSAGES / "odebrane-strona-1.html")
        .read_text()
        .replace(
            "sortuj_wg=otrzymano&amp;sortuj_typ=desc&amp;odebrane=2", query.replace("&", "&amp;")
        )
    )
    session = FakeSession({(INBOX, ""): html})
    with pytest.raises(MobiError, match="unexpected"):
        Service(session, store, clock).messages("inbox", 2)
    assert len(session.calls) == 1


def row(raw: str | None) -> MessageSummary:
    return MessageSummary(subject="s", date_raw=raw)


def test_message_day_takes_the_latest_year_with_that_weekday(store: Store, clock: Clock) -> None:
    service = make(store, clock)  # today is Monday 2026-11-23
    assert service.message_day(row("wt., 10 listopada, 13:44")) == date(2026, 11, 10)
    assert service.message_day(row("pt., 26 grudnia, 09:39")) == date(2025, 12, 26)
    assert service.message_day(row("wt., 15 października, 09:39")) == date(2024, 10, 15)
    assert service.message_day(row("xx., 10 listopada, 13:44")) is None
    assert service.message_day(row("wt., 10 lis, 13:44")) == date(2026, 11, 10)  # live list
    assert service.message_day(row(None)) is None


def test_a_next_link_to_another_page_is_refused(store: Store, clock: Clock) -> None:
    html = (
        (MESSAGES / "odebrane-strona-1.html")
        .read_text()
        .replace(
            "/dziennik/wiadomosci/?sortuj_wg=otrzymano&amp;sortuj_typ=desc&amp;odebrane=2",
            "/dziennik/wiadodebrana?id=1",
        )
    )
    session = FakeSession({(INBOX, ""): html})
    with pytest.raises(MobiError, match="unexpected"):
        Service(session, store, clock).messages("inbox", 2)


MSG = "/dziennik/wiadodebrana"


def message_session() -> FakeSession:
    return FakeSession({(MSG, "id=10148"): (MESSAGES / "odebrana-4-zalaczniki.html").read_text()})


def test_second_call_does_not_refetch_body(store: Store, clock: Clock) -> None:
    session = message_session()
    service = Service(session, store, clock)
    first = service.message("10148", "inbox")
    clock.now += timedelta(days=400)  # a body never expires
    second = service.message("10148", "inbox")
    assert len(session.calls) == 1 and second[0] == first[0]
    service.message("10148", "inbox", refresh=True)
    assert len(session.calls) == 2


def test_attachments_are_registered_with_stable_ids(store: Store, clock: Clock) -> None:
    service = Service(message_session(), store, clock)
    (message, *_), _, _ = service.message("10148", "inbox")
    assert message.attachments is not None
    ids = ["att:message:inbox-10148:0", "att:message:inbox-10148:3"]
    assert [service.attachment(i).filename for i in ids] == [
        message.attachments[0].filename,
        message.attachments[3].filename,
    ]
    link = service.attachment(ids[0]).source_ref
    assert link is not None and link.source_key.endswith("zalacznik=10181")
    service.message("10148", "inbox", refresh=True)
    assert service.attachment(ids[1]).filename == message.attachments[3].filename


def test_unknown_id_error_suggests_list_messages(store: Store, clock: Clock) -> None:
    class NotFound(FakeSession):
        def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
            request = httpx.Request("GET", f"https://school.example{path}")
            raise httpx.HTTPStatusError("", request=request, response=httpx.Response(404))

    service = Service(NotFound({}), store, clock)
    with pytest.raises(MobiError, match="list_messages"):
        service.message("1", "inbox")
    with pytest.raises(MobiError, match="list_messages"):
        service.message("12; DROP", "inbox")
    with pytest.raises(MobiError, match="No such attachment"):
        service.attachment("att:message:inbox-1:0")


HW = FIXTURES / "homework"
HW_CURRENT = "/dziennik/zadaniadomowe"
HW_ARCHIVE = "/dziennik/zadaniadomowearchiwalne"
HW_DETAIL = "/dziennik/wyslijzadanie/"


class RecordingSession(FakeSession):
    """FakeSession that records the HTTP method of every request kind the real Session has."""

    def __init__(self, pages: Mapping[tuple[str, str], str]) -> None:
        super().__init__(pages)
        self.methods: list[str] = []

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        self.methods.append("GET")
        return super().get(path, params)

    def post_form(self, *args: Any, **kwargs: Any) -> str:
        self.methods.append("POST")
        raise AssertionError("homework must never POST")

    def get_bytes(self, *args: Any, **kwargs: Any) -> bytes:
        self.methods.append("GET_BYTES")
        raise AssertionError("homework must not download")


def homework_session() -> RecordingSession:
    return RecordingSession(
        {
            (HW_CURRENT, ""): (HW / "zadaniadomowe.html").read_text(),
            (HW_ARCHIVE, ""): (HW / "zadaniadomowearchiwalne.html").read_text(),
            (HW_DETAIL, "id_zadania=10189&o=zadaniadomowe&uczen=10083"): (
                HW / "zadanie-zalacznik.html"
            ).read_text(),
            (HW_DETAIL, "id_zadania=10191&o=zadaniadomowe&strona=1&uczen=10083"): (
                HW / "zadanie.html"
            ).read_text(),
        }
    )


def test_homework_caches_per_scope_and_archive_is_opt_in(store: Store, clock: Clock) -> None:
    session = homework_session()
    service = Service(session, store, clock)
    assert len(service.homework(False)[0]) == 2
    assert session.calls == [(HW_CURRENT, "")]
    assert len(service.homework(True)[0]) == 11
    service.homework(True)
    assert len(session.calls) == 3  # current again, archive once; the repeat is cached
    clock.now += timedelta(minutes=31)
    service.homework(False)
    assert len(session.calls) == 4


def test_detail_uses_stored_link_parameters(store: Store, clock: Clock) -> None:
    session = homework_session()
    service = Service(session, store, clock)
    with pytest.raises(MobiError, match="list_homework"):
        service.homework_detail("10189")  # not listed yet: nothing is constructed
    assert not any(path == HW_DETAIL for path, _ in session.calls)
    service.homework(True)
    session.calls.clear()
    _, answers, _, _ = service.homework_detail("10191")
    assert session.calls == [(HW_DETAIL, "id_zadania=10191&o=zadaniadomowe&strona=1&uczen=10083")]
    assert len(answers) == 1
    service.homework_detail("10191")
    assert len(session.calls) == 1


def test_homework_attachments_are_registered(store: Store, clock: Clock) -> None:
    service = Service(homework_session(), store, clock)
    service.homework(False)
    (task, *_), _, _, _ = service.homework_detail("10189")
    assert task.attachments is not None and task.attachments[0].source_ref is not None
    assert task.attachments[0].source_ref.source_key == "att:homework:10189:0"
    link = service.attachment("att:homework:10189:0").source_ref
    assert link is not None and link.source_key.endswith("zalacznik=10200")


def test_no_request_is_a_post(store: Store, clock: Clock) -> None:
    session = homework_session()
    service = Service(session, store, clock)
    service.homework(True)
    service.homework_detail("10189")
    assert set(session.methods) == {"GET"}
    assert not any("zmien_status" in q for _, q in session.calls)


def test_archive_follows_pagination_links_up_to_ten_pages(store: Store, clock: Clock) -> None:
    class Endless(FakeSession):
        def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
            self.calls.append((path, "&".join(f"{k}={v}" for k, v in (params or {}).items())))
            if path == HW_CURRENT:
                return (HW / "zadaniadomowe.html").read_text()
            page = int((params or {}).get("strona", "1"))
            html = (HW / "zadaniadomowearchiwalne.html").read_text()
            return html.replace(
                '&amp;strona=1" title="Tekst146 1">1</a>',
                f'&amp;strona={page}" title="x">{page}</a>'
                f'<a href="{HW_ARCHIVE}/?uczen=10083&amp;strona={page + 1}">next</a>',
            )

    session = Endless({})
    service = Service(session, store, clock)
    service.homework(True)
    archive_calls = [c for c in session.calls if c[0] == HW_ARCHIVE]
    assert len(archive_calls) == 10


EX = FIXTURES / "exams"
EX_ARCHIVE = "/dziennik/sprawdzianyarchiwalne/"


def exam_session() -> FakeSession:
    return FakeSession(
        {
            ("/dziennik/sprawdziany", ""): exam_page("sprawdziany.html"),
            (EX_ARCHIVE, ""): exam_page("archiwum-strona-1.html"),
            (EX_ARCHIVE, "strona=2&uczen=10083"): exam_page("archiwum-strona-2.html"),
            (EX_ARCHIVE, "strona=3&uczen=10083"): exam_page("archiwum-strona-3.html"),
        }
    )


def test_exams_cache_per_scope_and_archive_follows_pagination(store: Store, clock: Clock) -> None:
    session = exam_session()
    service = Service(session, store, clock)
    assert len(service.exams(False)[0]) == 5
    service.exams(False)
    assert session.calls == [("/dziennik/sprawdziany", "")]
    assert len(service.exams(True)[0]) == 30
    # The archived scope is its own snapshot: current page again, then the archive pages.
    assert [c[1] for c in session.calls[1:]] == [
        "",
        "",
        "strona=2&uczen=10083",
        "strona=3&uczen=10083",
    ]


def test_exam_archive_follows_pagination_links_up_to_ten_pages(store: Store, clock: Clock) -> None:
    class Endless(FakeSession):
        def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
            self.calls.append((path, "&".join(f"{k}={v}" for k, v in (params or {}).items())))
            if path != EX_ARCHIVE:
                return exam_page("sprawdziany.html")
            page = int((params or {}).get("strona", "1"))
            return exam_page("archiwum-strona-1.html").replace(
                f'<a class="button" href="https://school.example{EX_ARCHIVE}?uczen=10083&amp;strona=2"',
                f'<a class="button" href="https://school.example{EX_ARCHIVE}?uczen=10083'
                f'&amp;strona={page + 1}"',
            )

    session = Endless({})
    Service(session, store, clock).exams(True)
    assert len([c for c in session.calls if c[0] == EX_ARCHIVE]) == 10


CAL = FIXTURES / "calendar"
CAL_PATH = "/dziennik/kalendarz"
WIDGET_PATH = "/dziennik/kalendarzklasowy"
DETAIL_PATH = "/dziennik/ajaxkalendarzklasowy"
_ARRAY_PAGE = (
    "<script>$(c).fullCalendar({ events: "
    '[{"id": "55", "title": "Trip", "start": "2026-09-22", "end": "2026-09-24",'
    ' "typ": "102", "uczen": "7"}] });</script>'
)


def test_calendar_is_cached_per_page(store: Store, clock: Clock) -> None:
    session = FakeSession({(CAL_PATH, ""): (CAL / "kalendarz.html").read_text()})
    session.pages[(WIDGET_PATH, "")] = (CAL / "kalendarzklasowy.html").read_text()
    service = Service(session, store, clock)
    assert len(service.calendar()[0]) == 26
    service.calendar()
    assert session.calls == [(CAL_PATH, ""), (WIDGET_PATH, "")]


def test_table_events_get_detail_forms_from_the_widget_array(store: Store, clock: Clock) -> None:
    table = (CAL / "kalendarz.html").read_text()
    array = (
        '<script>x({ events: [{"id": "10211", "title": "t", "start": "2026-11-12",'
        ' "typ": "5", "uczen": "7"}] });</script>'
    )
    session = FakeSession({(CAL_PATH, ""): table, (WIDGET_PATH, ""): array})
    session.forms[DETAIL_PATH] = (CAL / "szczegol-wycieczka.html").read_text()
    service = Service(session, store, clock)
    service.calendar()
    service.calendar_event("10211")
    assert session.posts == [(DETAIL_PATH, {"typ": "5", "uczen": "7", "id": "10211"})]


def test_detail_posts_form_encoded_to_allowed_path(store: Store, clock: Clock) -> None:
    session = FakeSession({(CAL_PATH, ""): _ARRAY_PAGE, (WIDGET_PATH, ""): _ARRAY_PAGE})
    session.forms[DETAIL_PATH] = (CAL / "szczegol-wycieczka.html").read_text()
    service = Service(session, store, clock)
    service.calendar()
    (event, *_), _, stale = service.calendar_event("55")
    assert session.posts == [(DETAIL_PATH, {"typ": "102", "uczen": "7", "id": "55"})]
    assert DETAIL_PATH in ALLOWED_POST_PATHS and len(ALLOWED_POST_PATHS) == 1
    assert event.title == "Wycieczka" and "Termin: 2026-09-22" in (event.description or "")
    assert str(event.period.start) == "2026-09-22" and not stale
    service.calendar_event("55")
    assert len(session.posts) == 1  # served from the store


def test_empty_get_body_is_not_treated_as_no_details(store: Store, clock: Clock) -> None:
    session = FakeSession({(CAL_PATH, ""): _ARRAY_PAGE, (WIDGET_PATH, ""): _ARRAY_PAGE})
    session.forms[DETAIL_PATH] = ""
    service = Service(session, store, clock)
    service.calendar()
    with pytest.raises(MobiError, match="empty detail response"):
        service.calendar_event("55")
    assert store.load_snapshot("calendar_event", "id=55") is None
    session.forms[DETAIL_PATH] = (CAL / "szczegol-wycieczka.html").read_text()
    (event, *_), _, _ = service.calendar_event("55")
    assert event.description  # the details come from the POST
    assert all(path != DETAIL_PATH for path, _ in session.calls)  # never a GET there


def test_calendar_event_unknown_is_an_error_and_without_form_is_the_list_row(
    store: Store, clock: Clock
) -> None:
    session = FakeSession({(CAL_PATH, ""): (CAL / "kalendarz.html").read_text()})
    session.pages[(WIDGET_PATH, "")] = (CAL / "kalendarzklasowy.html").read_text()
    service = Service(session, store, clock)
    service.calendar()
    with pytest.raises(MobiError, match="list_calendar"):
        service.calendar_event("nope")
    (event, *_), _, _ = service.calendar_event("10207")  # a table row carries no form fields
    assert event.source_ref and event.source_ref.source_key == "10207"
    assert session.posts == []  # the list row is everything; nothing is asked of the school


def test_announcements_and_behavior_cache_and_follow_the_pages(store: Store, clock: Clock) -> None:
    session = FakeSession(
        {
            ("/dziennik/komunikaty", ""): (
                FIXTURES / "announcements" / "komunikaty.html"
            ).read_text(),
            ("/dziennik/zachowanie", ""): (FIXTURES / "behavior" / "zachowanie.html").read_text(),
        }
    )
    service = Service(session, store, clock)
    assert service.announcements()[0] == []
    assert len(service.behavior()[0]) == 1
    service.announcements()
    service.behavior()
    assert session.calls == [("/dziennik/komunikaty", ""), ("/dziennik/zachowanie", "")]


def test_same_title_announcements_are_both_stored(
    store: Store, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mobidziennik.models import Announcement
    from mobidziennik.service import announcements as service_module

    items = [
        Announcement(title="Zebranie", body_text="maj"),
        Announcement(title="Zebranie", body_text="czerwiec"),
    ]
    monkeypatch.setattr(service_module, "parse_announcements", lambda html: items)
    Service(FakeSession({("/dziennik/komunikaty", ""): ""}), store, clock).announcements()
    assert len(store.records_first_seen_since("announcements", T0 - timedelta(seconds=1))) == 2


def test_week_before_the_school_year_is_empty_not_an_error(store: Store, clock: Clock) -> None:
    # The school answers a week it does not offer with another week.
    early = date(2026, 8, 24)
    session = FakeSession(
        {("/dziennik/frekwencja", f"data_poniedzialek={early}"): week_page(date(2026, 8, 31))}
    )
    assert Service(session, store, clock).attendance_week(early)[0] == []
