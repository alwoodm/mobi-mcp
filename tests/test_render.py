from datetime import UTC, date, datetime

import pytest

from mobidziennik.render import (
    ToolInputError,
    clamp_limit,
    date_range,
    pick,
    rows,
    within,
)

T0 = datetime(2026, 11, 23, 8, 5, tzinfo=UTC)
AS_OF = f"as of {T0.astimezone():%Y-%m-%d %H:%M}"


def test_rows_footer_counts_remaining() -> None:
    lines = [f"line {n}" for n in range(25)]
    assert rows(lines, 25, 20, T0, False).splitlines() == [
        *lines[:20],
        "… 5 more. Narrow the filter or raise limit.",
        AS_OF,
    ]
    # At the maximum, raising the limit is not possible.
    assert (
        rows([*lines, *lines, *lines, *lines, *lines], 125, 100, T0, False).splitlines()[-2]
        == "… 25 more. Narrow the filter."
    )


def test_rows_without_overflow_or_matches() -> None:
    assert rows(["a"], 1, 20, T0, False) == f"a\n{AS_OF}"
    assert rows([], 0, 20, T0, False) == f"Nothing matches the filters.\n{AS_OF}"


def test_rows_marks_stale() -> None:
    last = rows(["a"], 1, 20, T0, True).splitlines()[-1]
    assert last.startswith(f"STALE {AS_OF}")


def test_clamp_limit_bounds() -> None:
    assert clamp_limit(None) == 20
    assert clamp_limit(1) == 1
    assert clamp_limit(100) == 100
    assert clamp_limit(500) == 100
    for bad in (0, -3):
        with pytest.raises(ToolInputError, match="limit"):
            clamp_limit(bad)


def test_date_range_parses_iso_inclusive() -> None:
    assert date_range(None, None) == (None, None)
    assert date_range("2026-09-01", "2026-09-01") == (date(2026, 9, 1), date(2026, 9, 1))


def test_date_range_errors_say_what_to_change() -> None:
    with pytest.raises(ToolInputError, match=r'"1.09.2026".*ISO'):
        date_range("1.09.2026", None)
    with pytest.raises(ToolInputError, match="after"):
        date_range("2026-10-01", "2026-09-01")


def test_pick_matches_case_insensitively_and_lists_valid_values() -> None:
    assert pick("MATEMATYKA", ["fizyka", "matematyka"], "subject") == "matematyka"
    with pytest.raises(ToolInputError, match=r'Unknown subject "matma".*fizyka, matematyka'):
        pick("matma", ["matematyka", "fizyka"], "subject")


def test_within_is_inclusive_and_drops_undated_rows_only_when_bounded() -> None:
    day = date(2026, 10, 5)
    assert within(day, day, day)
    assert within(None, None, None)
    assert not within(None, day, None)
    assert not within(day, date(2026, 10, 6), None)
    assert not within(day, None, date(2026, 10, 4))
