"""Synthetic-only tests for tools/sanitize_fixtures.py. No real page is read here."""

import re

import pytest

from tools.sanitize_fixtures import LeakError, Sanitizer, check_leaks, files_with_host, parse

HOST = "real-school.mobidziennik.pl"

LIST = """<html><head><title>Wiadomości</title></head><body>
<div class="logo width1000"><small>Prywatna Szkoła Testowa w Mieście</small></div>
<ul><li class="li_no_hover"><strong>Jan Kowalski</strong></li></ul>
<table><tr class="podswietl" rel="5551234">
<td><a href="https://real-school.mobidziennik.pl/dziennik/wiadodebrana?id=5551234">Wycieczka do
muzeum</a></td><td>Anna Nowak</td><td>10.11.2026 08:15</td></tr>
<tr class="podswietl" rel="5559876"><td><a href="/dziennik/wiadodebrana?id=5559876">Zebranie</a>
</td><td>Anna Nowak</td><td>2026-11-12</td></tr></table>
<form><input type="hidden" name="token" value="abc123secret"></form>
<p>Kontakt: anna.nowak@example.com, tel. 601 234 567</p>
<!-- debug: Jan Kowalski -->
</body></html>"""

DETAIL = """<div class="wiadomosc" data-id="5551234"><h2>Wycieczka do muzeum</h2>
<p>Od: Anna Nowak</p>
<p>Proszę o zgody rodziców do piątku, zbiórka przed szkołą o ósmej rano z plecakiem.</p>
<a href="/dziennik/wiadodebrana/?id=5551234&amp;zalacznik=Zgoda%20Kowalski.pdf">Zgoda
Kowalski.pdf</a></div>"""

GRADES = """<table><tr class="subject"><td>matematyka</td><td>
<div class="page-marks-prt-mrk" data-id="8881234">4+</div>
<template><div class="panel-head-title">Oceny - I okres</div><table>
<tr><td><div class="page-marks-prt-subj-mrk" data-id="8881234">4+<sup>2</sup></div></td></tr>
<tr class="rowRolling"><td><p><b>Ocena: 4+</b></p><p><b>Waga:</b> 2</p>
<p>Wpisał(a): Jan Kowalski</p><p>Wpisano: 10 listopada 2026, godzina 12:34:56</p>
</td></tr></table></template></td></tr></table>"""

SCRIPT = """<div id="kalendarz"></div><script>var secret = "Jan Kowalski";
init({events: [{"id": "7771234", "title": "Wycieczka Jan Kowalski", "start": "2026-11-12"}]});
</script>"""


def sanitize(pages: dict[str, str], keep: tuple[str, ...] = ("matematyka",)):
    sanitizer = Sanitizer(HOST, list(pages.values()), keep=keep)
    return sanitizer, {name: sanitizer.sanitize(html) for name, html in pages.items()}


def test_sanitizer_is_deterministic():
    pages = {"list": LIST, "detail": DETAIL, "grades": GRADES}
    _, first = sanitize(pages)
    _, second = sanitize(pages)
    assert first == second
    assert first["list"] != LIST


def test_sanitizer_maps_ids_consistently():
    _, out = sanitize({"list": LIST, "detail": DETAIL})
    assert "5551234" not in out["list"] + out["detail"]
    assert "5559876" not in out["list"]
    list_ids = re.findall(r'rel="(\d+)"', out["list"])
    href_ids = re.findall(r"wiadodebrana\?id=(\d+)", out["list"])
    assert list_ids == href_ids
    assert len(set(list_ids)) == 2
    detail_id = re.search(r'data-id="(\d+)"', out["detail"])
    assert detail_id and detail_id[1] == list_ids[0]
    assert f"?id={list_ids[0]}&amp;zalacznik=" in out["detail"]


def test_sanitizer_removes_personal_data_and_keeps_structure():
    sanitizer, out = sanitize({"list": LIST, "detail": DETAIL, "grades": GRADES})
    text = "\n".join(out.values())
    for secret in (
        "real-school",
        "Kowalski",
        "Nowak",
        "Anna",
        "Szkoła Testowa",
        "anna.nowak",
        "601 234 567",
        "abc123secret",
        "muzeum",
        "plecakiem",
        "Zgoda",
        "debug",
    ):
        assert secret not in text, secret
    for kept in (
        'class="logo width1000"',
        'class="podswietl"',
        "10.11.2026 08:15",
        "2026-11-12",
        "matematyka",
        "Ocena: 4+",
        "Waga:",
        "Wpisano: 10 listopada 2026, godzina 12:34:56",
        "Wpisał(a): ",
        "/dziennik/wiadodebrana?id=",
        "school.example",
        ".pdf",
    ):
        assert kept in text, kept
    check_leaks(sanitizer, out)


def test_sanitized_grades_still_parse():
    from mobidziennik.parsers.grades import parse_grades

    _, out = sanitize({"grades": GRADES})
    (grade,) = parse_grades(out["grades"])
    assert (grade.subject, grade.display_value, grade.weight_label) == ("matematyka", "4+", "2")
    assert grade.teacher and "Kowalski" not in grade.teacher


def test_script_keeps_only_the_sanitized_events_array():
    sanitizer, out = sanitize({"calendar": SCRIPT})
    html = out["calendar"]
    assert "events: [" in html and "2026-11-12" in html
    for secret in ("7771234", "Kowalski", "var secret"):
        assert secret not in html, secret
    check_leaks(sanitizer, out)


def test_sanitizer_leak_check_fails_on_planted_name():
    # Lowercase identifiers are kept verbatim, so a login-like name planted there survives.
    planted = '<select name="uczen"><option>Jan Kowalski</option></select><div id="kowalski"></div>'
    sanitizer, out = sanitize({"planted": planted})
    with pytest.raises(LeakError) as error:
        check_leaks(sanitizer, out)
    assert "planted" in str(error.value)
    assert "owalski" not in str(error.value)


def test_capitalized_identifiers_and_external_links_are_replaced():
    html = (
        '<a rel="Kowalski" href="https://blog.example.org/jan-kowalski?ref=x">a</a>'
        '<a href="https://www.mobidziennik.pl/pomoc">b</a>'
    )
    _, out = sanitize({"page": html})
    assert "owalski" not in out["page"] and "blog.example.org" not in out["page"]
    assert 'href="https://external.example/wartosc' in out["page"]
    assert "https://www.mobidziennik.pl/pomoc" in out["page"]


SHORT_IDS = """<body uid="321"><table>
<tr uczen="321" rel="42"><td><a href="/dziennik/wiadodebrana?id=42&amp;uczen=321">a</a></td></tr>
<tr rel="7"><td><a href="/dziennik/wiadodebrana?id=7&amp;strona=2">b</a></td></tr></table>
<select name="uczen"><option value="321">Jan Kowalski</option></select>
<input type="checkbox" name="uczniowie[]" value="321"><td colspan="2" width="120">c</td></body>"""


def test_short_ids_are_mapped_consistently():
    sanitizer, out = sanitize({"page": SHORT_IDS})
    html = out["page"]
    uid = re.search(r'uid="(\d+)"', html)
    assert uid and uid[1] != "321"
    assert html.count(uid[1]) == 5  # uid, tr[uczen], ?uczen=, option and input values
    rels = re.findall(r'rel="(\d+)"', html)
    assert rels == re.findall(r"\?id=(\d+)", html) and "42" not in rels and "7" not in rels
    assert "strona=2" in html and 'colspan="2" width="120"' in html
    check_leaks(sanitizer, out)
    with pytest.raises(LeakError):
        check_leaks(sanitizer, {"planted": '<body uid="321"></body>'})
    with pytest.raises(LeakError):
        check_leaks(sanitizer, {"planted": '<a href="/dziennik/x?uczen=321">x</a>'})


@pytest.mark.parametrize(
    "plant",
    [
        '<a href="/dziennik/nowak/x">x</a>',
        '<div id="NOWAK"></div>',
        '<div id="ANowak"></div>',
        '<a href="/x?q=anowak">x</a>',
        '<div class="nowak-box"></div>',
    ],
)
def test_leak_check_finds_a_teacher_name_in_any_case(plant: str):
    sanitizer, out = sanitize({"page": "<p>Wpisał(a): Anna Nowak</p>" + plant})
    with pytest.raises(LeakError) as error:
        check_leaks(sanitizer, out)
    assert "names" in str(error.value) and "owak" not in str(error.value)


def test_surname_that_is_a_vocabulary_word_is_replaced():
    html = "<p>Wpisał(a): Anna Sobota</p><td>Sobota Anna</td><td>Maj\n  Jan</td><th>sobota</th>"
    _, out = sanitize({"page": html})
    assert "Sobota" not in out["page"] and "Maj" not in out["page"]
    assert "<th>sobota</th>" in out["page"] and "Wpisał(a): Osoba" in out["page"]


def test_capitalized_prefix_of_a_kept_word_is_replaced():
    sanitizer, out = sanitize({"page": "<td>Mate</td>"})
    assert "Mate" not in out["page"]
    check_leaks(sanitizer, out)
    _, out = sanitize({"page": "<td>mate</td>"})
    assert "<td>mate</td>" in out["page"]  # lowercase: a shortened subject name


def test_landline_and_bare_nine_digit_numbers():
    html = (
        "<p>tel. (22) 123 45 67, (22) 765-43-21, tel. 601234567</p>"
        '<td>123456789</td><a href="/x?id=123456789">a</a>'
    )
    sanitizer, out = sanitize({"page": html})
    page = out["page"]
    for secret in ("123 45 67", "765-43-21", "601234567", "123456789"):
        assert secret not in page, secret
    mapped = re.search(r"\?id=(\d+)", page)
    assert mapped and f"<td>{mapped[1]}</td>" in page
    check_leaks(sanitizer, out)


def test_files_with_host_names_only_the_files(tmp_path):
    (tmp_path / "doc.md").write_text("base: https://Real-School.mobidziennik.pl/")
    (tmp_path / "ok.md").write_text("base: https://school.example/")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\xff\xfe")
    found = files_with_host("real-school", tmp_path, ["doc.md", "ok.md", "logo.png"])
    assert found == ["doc.md"]


def test_markup_inside_a_tooltip_attribute_keeps_its_tags():
    box = '<div class="bx" title="08:00 - 08:45<br />matematyka<br />4a - Anna Nowak (12)"></div>'
    sanitizer, out = sanitize({"box": box})
    title = str(parse(out["box"]).div["title"])  # type: ignore[index]
    assert title.split("<br/>")[:2] == ["08:00 - 08:45", "matematyka"]
    assert "Nowak" not in title
    check_leaks(sanitizer, out)
