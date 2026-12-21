from collections.abc import Sequence
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..errors import LayoutError, MobiError
from ..models import ClassificationGrade, Grade, NamedRef
from ..normalization import normalize_details


def text(node: Tag | None) -> str:
    # types=None keeps template text (TemplateString), which the typed default skips.
    return node.get_text(" ", strip=True, types=None) if node else ""  # pyright: ignore[reportArgumentType]


def logged_in(soup: BeautifulSoup) -> None:
    if soup.select_one("input[type=password]"):
        raise MobiError(
            "The school showed the login page instead of data. "
            "Check that the account works in a browser."
        )


def parse_grades(html: str) -> list[Grade]:
    soup = BeautifulSoup(html, "html.parser")
    # Template content is inert to CSS selection; expose it for offline parsing.
    for template in soup.find_all("template"):
        template.name = "section"
        template["data-grade-template"] = "true"
    logged_in(soup)
    subjects = soup.select("tr.subject")
    if not subjects:
        raise LayoutError(
            "The grades page has an unknown layout, so an empty list cannot be confirmed; "
            "the parser needs an update."
        )
    grades: dict[str, Grade] = {}
    for subject in subjects:
        name = text(subject.find("td"))
        for mark in subject.select(".page-marks-prt-subj-mrk[data-id]"):
            row = mark.find_parent("tr")
            if row is None:
                raise LayoutError("A grade sits outside a table row; the parser needs an update.")
            marks = row.select(".page-marks-prt-subj-mrk[data-id]")
            detail = row.find_next_sibling("tr")
            if detail is None or "rowRolling" not in detail.get_attribute_list("class"):
                raise LayoutError("A grade has no details row; the parser needs an update.")
            groups: list[list[str]] = []
            for p in detail.select("p"):
                value = text(p)
                if value.startswith(("Ocena:", "Ocena anulowana:", "Opis oceny:")):
                    groups.append([])
                if groups:
                    groups[-1].append(value)
            if len(groups) != len(marks):
                raise LayoutError(
                    "Grades do not match their details one to one; the parser needs an update."
                )
            template = mark.find_parent("section", attrs={"data-grade-template": "true"})
            heading = text(template.select_one(".panel-head-title")) if template else ""
            display = BeautifulSoup(str(mark), "html.parser")
            for sup in display.select("sup"):
                sup.decompose()
            category = mark.find_parent(class_="acc-elm")
            description_cell = row.find("td", recursive=False)
            description = (
                text(description_cell)
                if description_cell and not description_cell.select_one(".page-marks-prt-subj-mrk")
                else ""
            )
            details = groups[marks.index(mark)]
            record: dict[str, Any] = {
                "source_id": mark["data-id"],
                "subject": name,
                "display_value": text(display),
                "description": description or None,
                "category": text(category.select_one(".acc-elm-head-left")) or None
                if category
                else None,
                "is_struck_through": "text-line-through" in mark.get_attribute_list("class"),
                "context": heading,
                "details": details,
            }
            grade = Grade(**record, **normalize_details(details))
            key = grade.source_id
            if key in grades and grades[key] != grade:
                raise LayoutError(
                    "One grade ID appears with different contents; the parser needs an update."
                )
            grades[key] = grade
    # A summary tile without a detailed record indicates an incomplete HTML response.
    summary_ids = {str(n["data-id"]) for n in soup.select(".page-marks-prt-mrk[data-id]")}
    if summary_ids - grades.keys():
        raise LayoutError(
            "Some grades on the page have no details; the page looks incomplete. "
            "Try again with refresh."
        )
    return list(grades.values())


def _is_justification(cells: Sequence[Tag]) -> bool:
    """Whether a row is the teacher's note under a grade ("Uzasadnienie oceny: ...")."""
    return len(cells) == 1 and text(cells[0]).startswith("Uzasadnienie oceny:")


def parse_final_grades(html: str) -> list[ClassificationGrade]:
    """Final grades (oceny klasyfikacyjne) from /mobile/oceny?koncowe=true; `-` means none yet."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    rolling = soup.select(".acc-elm-body tr.rowRolling")
    if not rolling:
        raise LayoutError(
            "The final grades page has an unknown layout; the parser needs an update."
        )
    grades: list[ClassificationGrade] = []
    for detail in rolling:
        subject = detail.find_previous_sibling("tr")
        name = text(subject.select_one("span.word-break")) if subject else ""
        # The server leaves the last label cell unclosed, so html.parser nests the value cell
        # inside it: search all cells and take the label from the first one's own text only.
        rows = [row.find_all("td") for row in detail.select("table tr")]
        pairs = [cells for cells in rows if not _is_justification(cells)]
        if not name or not pairs or any(len(cells) != 2 for cells in pairs):
            raise LayoutError(
                "A final grades row has an unknown layout; the parser needs an update."
            )
        for label_cell, value_cell in pairs:
            kind = " ".join("".join(label_cell.find_all(string=True, recursive=False)).split())
            if not kind:  # label wrapped in a tag: an average could pass as a grade
                raise LayoutError(
                    "A final grades row has an unknown layout; the parser needs an update."
                )
            value = text(value_cell)
            # Class and school averages share the table; they are not grades of the student.
            if kind.startswith("Średnia") or value == "-":
                continue
            grades.append(
                ClassificationGrade(subject=NamedRef(name=name), display_value=value, kind_raw=kind)
            )
    return grades


def parse_grade_subjects(html: str) -> list[NamedRef]:
    """Every subject on the partial or the final grades page, including ones without grades."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    # Partial page: first cell of tr.subject. Final page: span.word-break in the subject row.
    nodes = soup.select("tr.subject > td:first-child, .acc-elm-body tr > td > span.word-break")
    names = [text(node) for node in nodes]
    if not names or not all(names):
        raise LayoutError(
            "The grades page lists no subjects it can read; the parser needs an update."
        )
    return [NamedRef(name=name) for name in dict.fromkeys(names)]
