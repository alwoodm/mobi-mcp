from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.models import AttendanceSummary
from mobidziennik.parsers.attendance import (
    parse_attendance_summary,
    parse_attendance_week,
    parse_attendance_week_start,
)

FIXTURES = Path(__file__).parent / "fixtures" / "attendance"


def page(name: str) -> str:
    return (FIXTURES / name).read_text()


def whole_year(name: str) -> list[AttendanceSummary]:
    summaries = parse_attendance_summary(page(name))
    return [s for s in summaries if s.scope.filter_description == "Cały rok"]


def test_summary_has_one_row_per_subject_and_a_total() -> None:
    summaries = whole_year("statystyka.html")
    assert len(summaries) == 21
    [total] = [s for s in summaries if s.subject is None]
    assert total.reported_percentage == Decimal("69.11")
    assert total.reported_denominator == 327
    assert total.scope.filter_description == "Cały rok"
    assert {c.status.kind: c.count for c in total.counts or []} == {
        "present": 220,
        "late": 6,
        "excused": 101,
    }


def test_summary_of_one_subject_keeps_the_reported_percentage() -> None:
    [row] = [
        s
        for s in whole_year("statystyka.html")
        if s.subject and s.subject.name == "pracownia podstaw programowania"
    ]
    assert row.reported_percentage == Decimal("80.95")
    assert row.reported_denominator == 21


def test_full_week_records() -> None:
    records = parse_attendance_week(page("tydzien-2026-09-14.html"))
    assert len(records) == 34
    # Friday sits in a second table on the page.
    assert sum(r.lesson.period.start.weekday() == 4 for r in records) == 6
    first = records[0]
    assert first.source_ref is not None
    assert first.source_ref.source_key == "2026-09-14|0"
    assert first.status_raw == "+"
    assert first.attendance_status.kind == "excused"
    assert first.attendance_status.code == "+"
    assert first.attendance_status.label == "nieobecność usprawiedliwiona"
    assert first.lesson.subject.name == "pracownia podstaw programowania"
    assert first.lesson.lesson_number == "0"
    assert first.lesson.period.start.isoformat() == "2026-09-14T07:10:00+02:00"
    assert first.lesson.period.end is not None
    assert first.lesson.period.end.isoformat() == "2026-09-14T07:55:00+02:00"
    assert {r.attendance_status.kind for r in records} == {"excused", "present"}


def test_week_with_holiday_has_late_and_present() -> None:
    records = parse_attendance_week(page("tydzien-2026-11-09.html"))
    assert len(records) == 13
    [late] = [r for r in records if r.status_raw == "s"]
    assert late.source_ref.source_key == "2026-11-09|0"
    assert (late.attendance_status.code, late.attendance_status.label) == ("s", "spóźnienie")
    assert late.attendance_status.kind == "late"
    assert late.lesson.subject.name == "pracownia podstaw programowania"
    assert late.lesson.lesson_number == "0"
    assert late.lesson.period.start.isoformat() == "2026-11-09T07:10:00+01:00"
    assert late.lesson.period.end is not None
    assert late.lesson.period.end.isoformat() == "2026-11-09T07:55:00+01:00"


@pytest.mark.parametrize(
    "old",
    ["<td>220</td><td>6</td>", ">69.11</td></tr>"],
)
def test_unexpected_summary_cell_raises_layout_error(old: str) -> None:
    html = page("statystyka.html")
    assert old in html
    head, _, tail = html.rpartition(old)  # the last block is the whole-year one
    bad = head + old.replace("220", "-").replace("69.11", "n/a") + tail
    with pytest.raises(MobiError, match="needs an update"):
        parse_attendance_summary(bad)


def test_future_week_has_no_records() -> None:
    assert parse_attendance_week(page("tydzien-2026-11-23.html")) == []


def test_week_start_is_the_selected_option() -> None:
    assert parse_attendance_week_start(page("tydzien-2026-11-09.html")) == date(2026, 11, 9)


def test_unknown_status_code_raises() -> None:
    html = page("tydzien-2026-11-09.html").replace(">s</td>", ">Q</td>", 1)
    with pytest.raises(MobiError, match="not in the legend"):
        parse_attendance_week(html)


@pytest.mark.parametrize("parse", [parse_attendance_summary, parse_attendance_week])
def test_login_and_unknown_layout_raise(parse) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(MobiError, match="login page"):
        parse('<form><input type="password"></form>')
    with pytest.raises(MobiError, match="needs an update"):
        parse("<html><body><p>nothing</p></body></html>")


def test_live_attendance_summary_with_abbreviated_headers_parses() -> None:
    # Raw server HTML: short header words ("ob.", "nuspr.") with the long ones in title.
    summaries = parse_attendance_summary(page("live-statystyka.html"))
    periods = [s.scope.filter_description for s in summaries]
    assert periods.count("I okres") == periods.count("II okres") == periods.count("Cały rok") == 21
    totals = {s.scope.filter_description: s for s in summaries if s.subject is None}
    year = totals["Cały rok"]
    assert year.reported_percentage == Decimal("72.63") and year.reported_denominator == 369
    assert {c.status.kind: c.count for c in year.counts or []} == {
        "present": 262,
        "late": 6,
        "excused": 101,
    }
    assert [c.status.label for c in year.counts or []][:2] == ["Obecny", "Spóźnienie"]
    first = totals["I okres"]  # per-term columns: the first term is the whole year so far
    assert first.reported_percentage == Decimal("72.63") and first.reported_denominator == 369
    second = totals["II okres"]  # not started: the page reports 0 and no counts
    assert second.counts == [] and second.reported_denominator is None


def test_day_without_lessons_is_one_wide_cell() -> None:
    lesson = '<td><a class="info">1<span><strong>fizyka</strong> 08:00 - 08:45</span></a></td>'
    html = (
        '<div class="okienko_informacyjne">Legenda: <span>. obecność,</span></div>'
        '<table id="obecnosci_tabela">'
        '<tr><td></td><td rel="2026-08-31" colspan="2"></td><td rel="2026-09-01" colspan="2">'
        f'</td></tr><tr><td></td><td colspan="2"></td>{lesson}{lesson}</tr>'
        '<tr><td></td><td colspan="2"></td><td>.</td><td></td></tr></table>'
    )
    [record] = parse_attendance_week(html)
    assert record.lesson.period.start.date() == date(2026, 9, 1)
    assert record.lesson.subject.name == "fizyka"
