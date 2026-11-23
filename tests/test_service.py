from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from mobidziennik.config import Settings
from mobidziennik.errors import MobiError
from mobidziennik.models import Grade
from mobidziennik.parsers.grades import parse_grades
from mobidziennik.service import TTL, Service, open_service
from mobidziennik.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 11, 23, 8, 0, tzinfo=UTC)
GRADES = parse_grades((FIXTURES / "grades" / "mobile-oceny.html").read_text())


class FakeSession:
    """Serves saved pages by path and query; counts requests."""

    def __init__(self, pages: Mapping[tuple[str, str], str]) -> None:
        self.pages = dict(pages)
        self.calls: list[tuple[str, str]] = []

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        key = (path, "&".join(f"{k}={v}" for k, v in sorted((params or {}).items())))
        self.calls.append(key)
        return self.pages[key]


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
