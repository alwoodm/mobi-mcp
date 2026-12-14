from typing import Literal

from bs4 import BeautifulSoup, Tag

from ..errors import LayoutError
from ..models import Assessment, NamedRef, TimedPeriod
from ..normalization import moment
from .grades import logged_in, text

_LAYOUT = "The exam list has an unknown layout; the parser needs an update."
# The school's own words for the kinds we name; anything else is "other".
_KINDS: dict[str, Literal["test", "quiz", "other"]] = {"sprawdzian": "test", "kartkówka": "quiz"}


def parse_exams(html: str) -> tuple[list[Assessment], str | None]:
    """The rows of an exam list page (sprawdziany) and the href of the next archive page."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    table = soup.select_one("#content table.spis")
    header = text(table.select_one("tr.naglowek")) if table else ""
    if table is None or "Termin" not in header or "Rodzaj" not in header:
        raise LayoutError(_LAYOUT)
    rows: list[Assessment] = []
    for row in table.select("tr.komorka_biala, tr.komorka_kolor"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 6:
            raise LayoutError(_LAYOUT)
        when = moment(text(cells[0]), _LAYOUT)
        kind_tip = cells[3].find("span")
        kind = str(kind_tip.get("title", "")) if isinstance(kind_tip, Tag) else ""
        subject_tip = cells[2].find("span")
        subject = str(subject_tip.get("title", "")) if isinstance(subject_tip, Tag) else ""
        names = [text(s) for s in cells[5].select("span strong")]
        if when is None or not kind:
            raise LayoutError(_LAYOUT)
        rows.append(
            Assessment(
                kind_raw=kind,
                kind=_KINDS.get(kind.casefold(), "other"),
                period=TimedPeriod(start=when),
                subject=NamedRef(name=subject) if subject else None,
                description=text(cells[4]) or None,
                author=NamedRef(name=names[0]) if names else None,
                announced_at=moment(names[1], _LAYOUT) if len(names) > 1 else None,
            )
        )
    current = soup.select_one(".stronnicowanie a.button-current")
    following = current.find_next_sibling("a") if current else None
    href = following.get("href") if following else None
    return rows, str(href) if href else None
