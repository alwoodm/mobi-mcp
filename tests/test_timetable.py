from datetime import date
from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.models import NamedRef, SourceRef, Substitution
from mobidziennik.parsers.timetable import (
    parse_substitutions,
    parse_timetable_week,
    parse_timetable_week_start,
    parse_timetable_weeks,
)
from mobidziennik.render import timetable_line

FIXTURES = Path(__file__).parent / "fixtures"


def page(name: str) -> str:
    return (FIXTURES / "timetable" / name).read_text()


def test_full_week_records() -> None:
    entries = parse_timetable_week(page("podstawowy-2026-09-14.html"))
    assert len(entries) == 34
    first = entries[0]
    assert first.source_ref is not None
    assert first.source_ref.source_key == "2026-09-14|07:10|pracownia podstaw programowania"
    assert first.subject.name == "pracownia podstaw programowania"
    assert first.lesson_number == "0"
    assert first.teacher is not None and first.teacher.name == "Osoba46 Osoba26"
    assert first.room == "13 Tekst117"
    assert first.period.start.isoformat() == "2026-09-14T07:10:00+02:00"
    assert first.period.end is not None
    assert first.period.end.isoformat() == "2026-09-14T07:55:00+02:00"
    assert first.status == "planned"
    assert first.timetable_type == "podstawowy"


def test_substituted_lesson_keeps_the_school_mark() -> None:
    [sub] = [
        e
        for e in parse_timetable_week(page("podstawowy-2026-09-14.html"))
        if e.status_raw == "zastępstwo"
    ]
    assert sub.source_ref is not None
    assert sub.source_ref.source_key == "2026-09-18|08:00|zajęcia z Tekst106"
    assert sub.subject.name == "zajęcia z Tekst106"
    assert sub.teacher is not None and sub.room == "43"


def test_week_with_a_free_day_has_no_rows_on_it() -> None:
    entries = parse_timetable_week(page("podstawowy-2026-11-09.html"))
    assert len(entries) == 27
    assert {e.period.start.date() for e in entries} == {
        date(2026, 11, 9),
        date(2026, 11, 10),
        date(2026, 11, 12),
        date(2026, 11, 13),
    }
    cancelled = [e for e in entries if e.status == "cancelled"]
    assert len(cancelled) == 14
    assert all(e.teacher is None and e.room is None for e in cancelled)
    assert cancelled[0].subject.name == "pracownia programowania aplikacji mobilnych"


def test_empty_week_is_an_empty_list_not_an_error() -> None:
    assert parse_timetable_week(page("podstawowy-2027-01-18.html")) == []


def test_week_options_come_from_the_page() -> None:
    weeks = parse_timetable_weeks(page("podstawowy-2026-11-09.html"))
    assert len(weeks) == 43 and weeks[0] == date(2026, 8, 31) and weeks[-1] == date(2027, 6, 21)
    assert parse_timetable_week_start(page("podstawowy-2026-11-09.html")) == date(2026, 11, 9)


def test_extracurricular_plan_parses() -> None:
    entries = parse_timetable_week(page("pozalekcyjny-2026-11-09.html"))
    assert [e.status for e in entries] == ["cancelled"]


def test_login_page_and_unknown_layout_raise() -> None:
    login = '<html><body><input type="password"></body></html>'
    for parse in (parse_timetable_week, parse_timetable_weeks, parse_substitutions):
        with pytest.raises(MobiError, match="login page"):
            parse(login)
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_timetable_week('<html><body><div id="content">x</div></body></html>')
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_timetable_weeks('<html><body><div id="content">x</div></body></html>')


def test_box_outside_the_day_columns_raises() -> None:
    html = page("podstawowy-2026-11-09.html").replace("left: 0.5%", "left: 150%", 1)
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_timetable_week(html)


def test_substitutions_empty_page_and_unknown_layout() -> None:
    assert parse_substitutions((FIXTURES / "substitutions" / "zastepstwa.html").read_text()) == []
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_substitutions('<div id="content"><table><tr><td>x</td></tr></table></div>')
    with pytest.raises(MobiError, match="parser needs an update"):  # message plus real rows
        parse_substitutions('<div id="content">Brak zastępstw<table><tr><td>x</td></tr></table>')


def substitution(key: str, teacher: str) -> Substitution:
    ref = SourceRef(
        origin="mobidziennik",
        namespace="timetable",
        scope_key=key[:10],
        source_key=key,
        identity_kind="composite",
    )
    return Substitution(lesson=ref, replacement_teacher=NamedRef(name=teacher))


def test_substitution_is_marked_on_matching_lesson() -> None:
    entries = parse_timetable_week(page("podstawowy-2026-09-14.html"))
    target, other = entries[1], entries[0]
    assert target.source_ref and other.source_ref
    assert target.source_ref.source_key != other.source_ref.source_key
    subs = [substitution(target.source_ref.source_key, "Osoba99 X.")]
    assert timetable_line(target, subs).endswith(" | substitution: Osoba99 X.")
    assert timetable_line(other, subs).endswith(" | -")


def test_cancelled_lesson_is_marked() -> None:
    [first, *_] = [
        e
        for e in parse_timetable_week(page("podstawowy-2026-11-09.html"))
        if e.status == "cancelled"
    ]
    assert timetable_line(first) == (
        "2026-11-12|1 | 08:00-08:45 | pracownia programowania aplikacji mobilnych"
        " | - | - | cancelled"
    )


def test_box_without_text_span_is_a_layout_error() -> None:
    html = page("podstawowy-2026-11-09.html").replace("sr-only", "other")
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_timetable_week(html)


def test_unnumbered_lesson_has_unique_key_and_dash_number() -> None:
    entries = parse_timetable_week(page("podstawowy-2026-11-09.html"))
    unnumbered = [e for e in entries if e.lesson_number is None]
    assert unnumbered
    keys = [e.source_ref.source_key for e in entries if e.source_ref]
    assert len(set(keys)) == len(keys)
    assert timetable_line(unnumbered[0]).startswith(f"{unnumbered[0].period.start.date()}|- | ")
