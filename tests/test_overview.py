import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from mobidziennik import server
from mobidziennik.models import Substitution
from mobidziennik.models.common import AllDayPeriod, NamedRef
from mobidziennik.service import Service
from mobidziennik.store import Store
from tests.test_server import PAGES, FakeSession, call, session  # noqa: F401

START_PAGE = (Path(__file__).parent / "fixtures" / "context" / "mobile-glowna.html").read_text()


@pytest.fixture(autouse=True)
def start_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PAGES, ("/mobile/glowna", ""), START_PAGE)


def overview(**arguments: object) -> str:
    error, text = call(arguments, "get_overview")
    assert not error, text
    return text


def context() -> str:
    error, text = call({}, "get_context")
    assert not error, text
    return text


def test_context_lists_subjects_and_disclaimer() -> None:
    text = context()
    assert "Student: Osoba9 Osoba10" in text
    assert "Term: I okres" in text
    assert "Today: 2026-11-23 (Europe/Warsaw)" in text
    assert "biologia" in text and "j. angielski" in text
    assert "Teachers: " in text and "list_grades" in text
    assert "not affiliated with WizjaNet" in text


def test_context_without_the_start_page_omits_the_student(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(PAGES, ("/mobile/glowna", ""), "<html><body>x</body></html>")
    text = context()
    assert "Student" not in text and "biologia" in text


def test_overview_default_since_uses_previous_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [datetime(2026, 11, 12, 9, 0, tzinfo=UTC)]
    store = Store(":memory:")
    service = Service(FakeSession(), store, lambda: clock[0])
    monkeypatch.setattr(server, "service", lambda: service)
    assert overview().startswith("First run")
    clock[0] += timedelta(hours=3)
    assert overview().startswith("Since 2026-11-12 10:00.")  # 09:00 UTC is 10:00 in Warsaw
    assert "New grades: none" in overview()


def test_overview_first_run_uses_grade_dates_not_first_seen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [datetime(2026, 11, 12, 9, 0, tzinfo=UTC)]
    service = Service(FakeSession(), Store(":memory:"), lambda: clock[0])
    monkeypatch.setattr(server, "service", lambda: service)
    first = overview()
    assert "First run: grades dated since 2026-11-05, by their own date." in first
    assert "2026-11-10" in first and "2026-10-30" not in first
    assert "New grades" in first


def test_overview_caps_each_section_at_5_rows_with_more_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = Service(FakeSession(), Store(":memory:"), lambda: datetime(2026, 11, 12, tzinfo=UTC))
    monkeypatch.setattr(server, "service", lambda: service)
    block = overview().split("Unread messages")[0]
    rows = [line for line in block.splitlines() if line[:1].isdigit() and " | " in line]
    assert len(rows) == 5
    assert "… 1 more. Use list_grades." in block


def test_overview_survives_one_failing_section(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(PAGES, ("/dziennik/zastepstwa", ""))
    text = overview()
    assert "Substitutions: unavailable (" in text
    assert "New grades" in text and "Exams, next 7 days" in text


def test_overview_fits_3000_characters_and_opens_no_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeSession()
    service = Service(fake, Store(":memory:"), lambda: datetime(2026, 11, 12, tzinfo=UTC))
    monkeypatch.setattr(server, "service", lambda: service)
    assert len(overview()) < 3000
    assert not [c for c in fake.calls if "wiadodebrana" in c[0]]


def fixed_service(monkeypatch: pytest.MonkeyPatch) -> Service:
    service = Service(FakeSession(), Store(":memory:"), lambda: datetime(2026, 11, 12, tzinfo=UTC))
    monkeypatch.setattr(server, "service", lambda: service)
    return service


def test_overview_first_run_with_since_still_uses_grade_dates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed_service(monkeypatch)
    text = overview(since="2026-11-01")
    assert text.startswith("First run: grades dated since 2026-11-05")
    assert "2026-10-30" not in text


def test_overview_stays_first_run_when_grades_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed_service(monkeypatch)
    page = PAGES[("/mobile/oceny", "")]
    monkeypatch.delitem(PAGES, ("/mobile/oceny", ""))
    assert "New grades: unavailable (" in overview()
    monkeypatch.setitem(PAGES, ("/mobile/oceny", ""), page)
    assert overview().startswith("First run")


def test_overview_new_grades_ignore_other_terms(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [datetime(2026, 11, 12, 9, 0, tzinfo=UTC)]
    service = Service(FakeSession(), Store(":memory:"), lambda: clock[0])
    monkeypatch.setattr(server, "service", lambda: service)
    overview()
    clock[0] += timedelta(minutes=30)
    other_term = PAGES[("/mobile/oceny", "")].replace('data-id="1', 'data-id="9')
    monkeypatch.setitem(PAGES, ("/mobile/oceny", "semestr=1"), other_term)
    service.grades(1)  # another term's grades enter the store
    clock[0] += timedelta(minutes=30)
    assert "New grades: none" in overview()


def test_overview_new_grades_are_listed_newest_first(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed_service(monkeypatch)
    overview()
    text = overview(since="2026-11-01")
    ids = re.findall(r'data-id="(\d+)"', PAGES[("/mobile/oceny", "")])
    assert text.split("New grades:\n")[1].startswith(max(ids, key=int) + " |")


def test_context_failed_start_page_is_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PAGES, ("/mobile/glowna", ""), "<html><body>x</body></html>")
    grades_page = PAGES[("/mobile/oceny", "")]
    monkeypatch.delitem(PAGES, ("/mobile/oceny", ""))
    assert "Student: unavailable" in context()
    monkeypatch.setitem(PAGES, ("/mobile/oceny", ""), grades_page)
    monkeypatch.setitem(PAGES, ("/mobile/glowna", ""), START_PAGE)
    assert "Student: Osoba9 Osoba10" in context()


def test_overview_says_when_only_the_newest_inbox_page_was_checked() -> None:
    assert "newest inbox page" in overview()


def test_overview_substitutions_pick_the_next_day_with_any(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def sub(day: int, text: str) -> Substitution:
        period = AllDayPeriod(start=date(2026, 11, day), end=date(2026, 11, day))
        return Substitution(
            period=period, replacement_teacher=NamedRef(name="Osoba1"), description=text
        )

    service = fixed_service(monkeypatch)
    rows = [sub(10, "past"), sub(16, "later"), sub(13, "next"), sub(13, "next two")]
    monkeypatch.setattr(service, "substitutions", lambda refresh=False: (rows, None, False))
    text = overview()
    assert "2026-11-13 | Osoba1 | next" in text and "next two" in text
    assert "past" not in text and "later" not in text
