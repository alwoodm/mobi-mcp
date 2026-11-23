import re
from decimal import Decimal
from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.behavior import parse_behavior

FIXTURES = Path(__file__).parent / "fixtures" / "behavior"


def page() -> str:
    return (FIXTURES / "zachowanie.html").read_text()


def without_notes() -> str:
    html = page()
    start = html.index('<div class="uwaga">')
    html = html[:start] + html[html.index("</div>\n </div>", start) + len("</div>\n") :]
    return re.sub(r"(text-align:center;;color:#10236;\">)1<", r"\g<1>0<", html)


def test_the_note_is_read() -> None:
    (note,) = parse_behavior(page())
    assert note.kind_raw == "pozytywna" and note.kind == "positive"
    assert note.points == Decimal(20)
    assert note.body_text == "Tekst360."
    assert note.author is not None and note.author.name == "Tekst362"
    assert str(note.entered_at) == "2026-10-01 08:33:14+02:00"


def test_page_without_notes_is_an_empty_list() -> None:
    assert parse_behavior(without_notes()) == []


def test_points_absent_is_none_not_zero() -> None:
    html = page().replace('<span class="czerwony2">(Tekst349: 20)</span>', "")
    (note,) = parse_behavior(html)
    assert note.points is None


def test_negative_points_and_unknown_kind() -> None:
    html = (
        page().replace("(Tekst349: 20)", "(Tekst349: -5)").replace("Uwaga pozytywna", "Uwaga inna")
    )
    (note,) = parse_behavior(html)
    assert note.points == Decimal(-5)
    assert note.kind == "other" and note.kind_raw == "inna"


def test_login_page_raises() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_behavior('<form><input type="password"></form>')


def test_unknown_layout_raises() -> None:
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_behavior("<html><body><div id='content'><h1>x</h1></div></body></html>")
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_behavior(page().replace("08:33:14", ""))


def test_missing_notes_with_nonzero_statistics_raise() -> None:
    html = page()
    start = html.index('<div class="uwaga">')
    html = html[:start] + html[html.index("</div>\n </div>", start) + len("</div>\n") :]
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_behavior(html)


def test_clock_before_the_date_does_not_cut_the_teacher() -> None:
    html = page().replace("(kategoria: Tekst352", "(kategoria: 8:00 Tekst352")
    (note,) = parse_behavior(html)
    assert note.author is not None and note.author.name == "Tekst362"
