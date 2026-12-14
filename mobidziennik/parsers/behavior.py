import re
from decimal import Decimal
from typing import Literal

from bs4 import BeautifulSoup, Tag

from ..errors import LayoutError
from ..models import BehaviorEntry, NamedRef
from ..normalization import moment
from .grades import logged_in, text

_LAYOUT = "The behavior page has an unknown layout; the parser needs an update."
_POINTS = re.compile(r"\([^():]+:\s*(-?\d+(?:[.,]\d+)?)\)")
_AT = re.compile(r"godzina\s+\d{1,2}:\d{2}(?::\d{2})?")
_KINDS: dict[str, Literal["positive", "negative", "neutral"]] = {
    "pozytywna": "positive",
    "negatywna": "negative",
    "neutralna": "neutral",
}


def parse_behavior(html: str) -> list[BehaviorEntry]:
    """The notes (uwagi) of the page: kind, text, points when shown, time and teacher."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    if not any(text(h).endswith("statystyka uwag") for h in soup.select("#content h1")):
        raise LayoutError(_LAYOUT)
    notes = soup.select("#content div.uwaga")
    if not notes:
        # Empty only when the statistics prove it: every count cell reads 0.
        cells = [row.find_all("td") for row in soup.select("#content table.spis tr")]
        if any(text(c[-1]).isdigit() and text(c[-1]) != "0" for c in cells if c):
            raise LayoutError(_LAYOUT)
    entries: list[BehaviorEntry] = []
    for note in notes:
        image = note.find("img")
        alt = str(image.get("alt", "")) if isinstance(image, Tag) else ""
        kind_raw = alt.removeprefix("Uwaga").strip()
        detail = text(note.select_one(".uwaga_opis"))
        points = note.select_one(".czerwony2")
        # The note's own text: direct text and inline markup, not the image, points or detail line.
        parts = [
            text(child) if isinstance(child, Tag) else str(child).strip()
            for child in note.children
            if not (isinstance(child, Tag) and child.name in {"img", "div", "span"})
        ]
        body = " ".join(p for p in parts if p)
        when = moment(detail, _LAYOUT)
        clock = _AT.search(detail)
        if not kind_raw or not body or when is None or clock is None:
            raise LayoutError(_LAYOUT)
        teacher = detail[clock.end() :].strip()
        found = _POINTS.search(text(points)) if points else None
        entries.append(
            BehaviorEntry(
                kind_raw=kind_raw,
                kind=_KINDS.get(kind_raw.casefold(), "other"),
                body_text=body,
                author=NamedRef(name=teacher) if teacher else None,
                points=Decimal(found[1].replace(",", ".")) if found else None,
                entered_at=when,
            )
        )
    return entries
