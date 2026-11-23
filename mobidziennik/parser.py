from bs4 import BeautifulSoup

from .errors import MobiError
from .models import Grade
from .normalization import normalize_details


def text(node):
    return node.get_text(" ", strip=True, types=None) if node else ""


def parse_grades(html: str) -> list[Grade]:
    soup = BeautifulSoup(html, "html.parser")
    # Template content is inert to CSS selection; expose it for offline parsing.
    for template in soup.find_all("template"):
        template.name = "section"
        template["data-grade-template"] = "true"
    if soup.select_one("input[type=password]"):
        raise MobiError("Brak zalogowanej sesji lub wymagany dodatkowy krok logowania.")
    subjects = soup.select("tr.subject")
    if not subjects:
        raise MobiError("Nie rozpoznano widoku ocen; nie można potwierdzić pustej listy.")
    grades = {}
    for subject in subjects:
        name = text(subject.find("td"))
        for mark in subject.select(".page-marks-prt-subj-mrk[data-id]"):
            row = mark.find_parent("tr")
            marks = row.select(".page-marks-prt-subj-mrk[data-id]")
            detail = row.find_next_sibling("tr")
            if detail is None or "rowRolling" not in detail.get("class", []):
                raise MobiError("Brak szczegółów oceny; struktura strony mogła się zmienić.")
            groups = []
            for p in detail.select("p"):
                value = text(p)
                if value.startswith(("Ocena:", "Ocena anulowana:", "Opis oceny:")):
                    groups.append([])
                if groups:
                    groups[-1].append(value)
            if len(groups) != len(marks):
                raise MobiError("Nie można jednoznacznie powiązać ocen ze szczegółami.")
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
            record = {
                "source_id": mark["data-id"],
                "subject": name,
                "display_value": text(display),
                "description": description or None,
                "category": text(category.select_one(".acc-elm-head-left")) or None
                if category
                else None,
                "is_struck_through": "text-line-through" in mark.get("class", []),
                "context": heading,
                "details": groups[marks.index(mark)],
            }
            record = Grade(**record, **normalize_details(record["details"]))
            key = record.source_id
            if key in grades and grades[key] != record:
                raise MobiError("Sprzeczne reprezentacje tego samego ID oceny.")
            grades[key] = record
    # A summary tile without a detailed record indicates an incomplete HTML response.
    summary_ids = {n["data-id"] for n in soup.select(".page-marks-prt-mrk[data-id]")}
    if summary_ids - grades.keys():
        raise MobiError("Nie pobrano szczegółów wszystkich widocznych ocen.")
    return list(grades.values())
