import unittest
from pathlib import Path

import httpx

from mobidziennik.client import login, request
from mobidziennik.errors import MobiError
from mobidziennik.parsers.grades import parse_final_grades, parse_grade_subjects, parse_grades

FIXTURES = Path(__file__).parent / "fixtures"

HTML = """<table><tr class="subject"><td>Matematyka</td><td>
<div class="page-marks-prt-mrk" data-id="42">4+</div>
<template><div class="panel-head-title">Oceny - I okres</div><table>
<tr><td><div class="page-marks-prt-subj-mrk" data-id="42">4+<sup>2</sup></div></td></tr>
<tr class="rowRolling"><td><p><b>Ocena: 4+</b></p><p><b>Waga:</b> 2</p></td></tr>
</table></template></td></tr></table>"""


class GradesTests(unittest.TestCase):
    def test_template_and_summary_deduplication(self):
        grades = parse_grades(HTML)
        self.assertEqual(len(grades), 1)
        self.assertEqual(grades[0].display_value, "4+")
        self.assertEqual(grades[0].subject, "Matematyka")
        self.assertEqual(grades[0].details, ["Ocena: 4+", "Waga: 2"])

    def test_description_from_adjacent_cell_and_category(self):
        html = HTML.replace(
            "<table>\n<tr>",
            '<div class="acc-elm"><div class="acc-elm-head-left">Sprawdzian</div>'
            "<table>\n<tr><td>Równania liniowe</td>",
        )
        html = html.replace("</table></template>", "</table></div></template>")
        grade = parse_grades(html)[0]
        self.assertEqual(grade.description, "Równania liniowe")
        self.assertEqual(grade.category, "Sprawdzian")

    def test_sanitized_mobile_grades_fixture(self):
        html = (FIXTURES / "grades" / "mobile-oceny.html").read_text()
        grades = parse_grades(html)
        self.assertEqual(len(grades), 71)
        self.assertEqual(len({g.subject for g in grades}), 17)
        self.assertEqual(len({g.source_id for g in grades}), len(grades))
        for grade in grades:
            self.assertTrue(grade.subject and grade.display_value and grade.details)
            self.assertIsNotNone(grade.teacher)
            self.assertIsNotNone(grade.weight_label)
            self.assertIsNotNone(grade.entered_at)

    def test_login_page_is_not_empty_grades(self):
        with self.assertRaises(MobiError):
            parse_grades('<input type="password">')

    def test_missing_details_rejected(self):
        with self.assertRaises(MobiError):
            parse_grades(HTML.replace("rowRolling", "changed"))

    def test_unknown_page_rejected(self):
        with self.assertRaisesRegex(MobiError, "unknown layout.*parser needs an update"):
            parse_grades("<h1>Awaria</h1>")

    def test_grade_subjects_include_subjects_without_grades(self):
        for page in ("mobile-oceny.html", "mobile-oceny-koncowe.html"):
            subjects = parse_grade_subjects((FIXTURES / "grades" / page).read_text())
            names = [s.name for s in subjects]
            with self.subTest(page=page):
                self.assertEqual(len(names), 18)
                self.assertEqual(len(set(names)), 18)
                self.assertIn("zajęcia z wychowawcą", names)

    def test_grade_subjects_reject_unknown_layout(self):
        for html in ("<h1>Awaria</h1>", '<input type="password">'):
            with self.subTest(html=html[:20]), self.assertRaises(MobiError):
                parse_grade_subjects(html)

    def test_login_preserves_hidden_fields_and_cookies(self):
        def handler(req):
            if req.method == "GET":
                return httpx.Response(
                    200,
                    headers={"set-cookie": "session=test; Path=/"},
                    text="""
                <form method="post"><input name="login"><input name="haslo" type="password">
                <input type="hidden" name="csrf" value="synthetic"></form>""",
                )
            self.assertIn("session=test", req.headers["cookie"])
            self.assertIn(b"csrf=synthetic", req.content)
            self.assertIn(b"haslo=test-password", req.content)
            return httpx.Response(200)

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            login(client, "https://school.example", "test-user", "test-password")

    def test_external_redirect_blocked(self):
        with (
            httpx.Client(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(302, headers={"location": "https://other.example"})
                )
            ) as client,
            self.assertRaises(MobiError),
        ):
            request(client, "https://school.example", "GET", "https://school.example/")

    def test_final_grades_fixture_without_values_is_empty(self):
        html = (FIXTURES / "grades" / "mobile-oceny-koncowe.html").read_text()
        self.assertEqual(parse_final_grades(html), [])

    def test_final_grades_keep_values_and_skip_averages(self):
        grades = parse_final_grades(FINAL_HTML)
        self.assertEqual(
            [(g.subject.name, g.kind_raw, g.display_value) for g in grades],
            [("matematyka", "Śródroczna", "4")],
        )

    def test_live_final_grades_parse(self):
        # Raw server HTML leaves the last label cell unclosed, so html.parser nests the value
        # cell inside it; a browser-saved DOM closes it.
        html = (FIXTURES / "grades" / "live-mobile-oceny-koncowe.html").read_text()
        self.assertEqual(parse_final_grades(html), [])  # no final grades given yet
        grades = parse_final_grades(FINAL_RAW_HTML)
        self.assertEqual(
            [(g.subject.name, g.kind_raw, g.display_value) for g in grades],
            [("matematyka", "Śródroczna", "4")],
        )

    def test_final_grades_skip_the_justification_of_a_grade(self):
        # The register adds this row under a grade the teacher had to justify, such as a 6.
        self.assertEqual(
            [(g.kind_raw, g.display_value) for g in parse_final_grades(FINAL_JUSTIFIED_HTML)],
            [("Śródroczna", "4")],
        )

    def test_final_grades_other_wide_row_is_an_unknown_layout(self):
        html = FINAL_JUSTIFIED_HTML.replace("Uzasadnienie oceny:", "Nowa etykieta:")
        with self.assertRaisesRegex(MobiError, "unknown layout"):
            parse_final_grades(html)

    def test_final_grades_label_in_a_tag_is_an_unknown_layout(self):
        # An empty label would let an average through as a grade.
        html = FINAL_HTML.replace("<td>Średnia klasy</td>", "<td><b>Średnia klasy</b></td>")
        with self.assertRaisesRegex(MobiError, "unknown layout"):
            parse_final_grades(html)

    def test_final_grades_reject_unknown_layout(self):
        for html in ("<h1>Awaria</h1>", '<input type="password">', HTML):
            with self.subTest(html=html[:20]), self.assertRaises(MobiError):
                parse_final_grades(html)


FINAL_HTML = """<div class="acc-elm-body"><table><tbody>
<tr><td><span class="word-break">matematyka</span></td><td></td></tr>
<tr class="rowRolling"><td colspan="2"><table><tbody>
<tr><td>Przewidywana śródroczna</td><td class="text-right">-</td></tr>
<tr><td>Śródroczna</td><td class="text-right">4</td></tr>
<tr><td>Średnia klasy</td><td class="text-right">3,51</td></tr>
</tbody></table></td></tr>
<tr class="bg-gray"><td>Średnia</td><td>3,9</td></tr>
</tbody></table></div>"""


FINAL_RAW_HTML = """<div class="acc-elm-body"><table>
<tr><td><span class="word-break">matematyka</span></td><td></td></tr>
<tr class="rowRolling"><td colspan="2"><div><div><table>
<tr><td>Śródroczna</td><td class="text-right">4</td></tr>
<tr><td>Średnia klasy</td><td class="text-right">3,51</td></tr>
<tr><td>Średnia szkoły
<td class="text-right">3,40</td></tr>
</table> </div></div></td></tr>
</table></div>"""

FINAL_JUSTIFIED_HTML = FINAL_RAW_HTML.replace(
    "<tr><td>Średnia klasy</td>",
    """<tr><td class="text-justify" colspan="2"><b>Uzasadnienie oceny:</b> Tekst.</td></tr>
<tr><td>Średnia klasy</td>""",
)


if __name__ == "__main__":
    unittest.main()
