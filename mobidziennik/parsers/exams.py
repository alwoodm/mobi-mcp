import re
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from ..errors import MobiError
from ..models import Assessment, NamedRef, TimedPeriod
from ..normalization import MONTHS
from .grades import logged_in, text

_LAYOUT = "The exam list has an unknown layout; the parser needs an update."
_DATE = re.compile(r"(\d{1,2}) (\w+) (\d{4})")
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_ZONE = ZoneInfo("Europe/Warsaw")
# The school's own words for the kinds we name; anything else is "other".
_KINDS: dict[str, Literal["test", "quiz", "other"]] = {"sprawdzian": "test", "kartkówka": "quiz"}


def _moment(value: str) -> datetime | None:
    """The first date in `value` with the first clock time after it, in the school's zone."""
    found = _DATE.search(value)
    if not found or found[2] not in MONTHS:
        return None
    clock = _CLOCK.search(value, found.end())
    if clock is None:
        return None
    try:
        day = date(int(found[3]), MONTHS[found[2]], int(found[1]))
        hour, minute, second = int(clock[1]), int(clock[2]), int(clock[3] or 0)
        return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=_ZONE)
    except ValueError:
        raise MobiError(_LAYOUT) from None


def parse_exams(html: str) -> tuple[list[Assessment], str | None]:
    """The rows of an exam list page (sprawdziany) and the href of the next archive page."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    table = soup.select_one("#content table.spis")
    header = text(table.select_one("tr.naglowek")) if table else ""
    if table is None or "Termin" not in header or "Rodzaj" not in header:
        raise MobiError(_LAYOUT)
    rows: list[Assessment] = []
    for row in table.select("tr.komorka_biala, tr.komorka_kolor"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 6:
            raise MobiError(_LAYOUT)
        when = _moment(text(cells[0]))
        kind_tip = cells[3].find("span")
        kind = str(kind_tip.get("title", "")) if isinstance(kind_tip, Tag) else ""
        subject_tip = cells[2].find("span")
        subject = str(subject_tip.get("title", "")) if isinstance(subject_tip, Tag) else ""
        names = [text(s) for s in cells[5].select("span strong")]
        if when is None or not kind:
            raise MobiError(_LAYOUT)
        rows.append(
            Assessment(
                kind_raw=kind,
                kind=_KINDS.get(kind.casefold(), "other"),
                period=TimedPeriod(start=when),
                subject=NamedRef(name=subject) if subject else None,
                description=text(cells[4]) or None,
                author=NamedRef(name=names[0]) if names else None,
                announced_at=_moment(names[1]) if len(names) > 1 else None,
            )
        )
    current = soup.select_one(".stronnicowanie a.button-current")
    following = current.find_next_sibling("a") if current else None
    href = following.get("href") if following else None
    return rows, str(href) if href else None
