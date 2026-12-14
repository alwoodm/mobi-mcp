import json
import re
from datetime import date, datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..errors import LayoutError
from ..models import AllDayPeriod, CalendarEvent, SourceRef, TimedPeriod
from ..normalization import MONTHS
from .grades import logged_in, text

_LAYOUT = "The calendar has an unknown layout; the parser needs an update."
_DATE = re.compile(r"(\d{1,2}) (\w+) (\d{4})")
_ARRAY = re.compile(r"\bevents\s*:\s*(?=\[)")
_ZONE = ZoneInfo("Europe/Warsaw")


def _ref(key: str) -> SourceRef:
    return SourceRef(origin="mobidziennik", namespace="calendar", scope_key="list", source_key=key)


def _when(value: object) -> date | datetime:
    try:
        stamp = str(value)
        if len(stamp) == 10:
            return date.fromisoformat(stamp)
        parsed = datetime.fromisoformat(stamp)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=_ZONE)
    except ValueError:
        raise LayoutError(_LAYOUT) from None


def _period(start: date | datetime, end: date | datetime | None) -> AllDayPeriod | TimedPeriod:
    try:
        if isinstance(start, datetime):
            return TimedPeriod(start=start, end=end if isinstance(end, datetime) else None)
        return AllDayPeriod(start=start, end=end if isinstance(end, date) else start)
    except ValueError:
        raise LayoutError(_LAYOUT) from None


def _from_array(items: object) -> list[CalendarEvent]:
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):  # pyright: ignore[reportUnknownVariableType]
        raise LayoutError(_LAYOUT)
    events: list[CalendarEvent] = []
    for item in cast(list[dict[str, Any]], items):
        if not item.get("title") or not item.get("start"):
            raise LayoutError(_LAYOUT)
        key = str(item.get("id") or "")
        end = item.get("end")
        form = {"typ": str(item.get("typ", "")), "uczen": str(item.get("uczen", "")), "id": key}
        if key.count(";") == 2:
            # The server sends "typ;uczen;id" in one field; the page's own script splits it
            # and asks for details only when the last part is not empty.
            typ, uczen, key = key.split(";")
            form = {"typ": typ if key else "", "uczen": uczen, "id": key}
        events.append(
            CalendarEvent(
                title=str(item["title"]),
                period=_period(_when(item["start"]), _when(end) if end else None),
                description=str(item.get("comment") or "") or None,
                source_ref=_ref(key) if key else None,
                # Synthetic entries (holidays, term borders) have no ID and no detail record.
                is_synthetic=None if key else True,
                detail_form=form if key and form["typ"] else None,
            )
        )
    return events


def _day(value: str) -> date:
    found = _DATE.search(value)
    if not found or found[2] not in MONTHS:
        raise LayoutError(_LAYOUT)
    try:
        return date(int(found[3]), MONTHS[found[2]], int(found[1]))
    except ValueError:
        raise LayoutError(_LAYOUT) from None


def _from_table(soup: BeautifulSoup) -> list[CalendarEvent]:
    table = soup.select_one("#content table.spis")
    header = text(table.select_one("tr.naglowek")) if table else ""
    if table is None or "Termin" not in header or "Kategoria" not in header:
        raise LayoutError(_LAYOUT)
    events: list[CalendarEvent] = []
    for row in table.select("tr[rel]"):
        cells = row.find_all("td", recursive=False)
        detail = row.find_next_sibling("tr")
        if len(cells) != 4 or not row.get("rel"):
            raise LayoutError(_LAYOUT)
        days = [_day(part) for part in text(cells[0]).split(" - ")]
        comment = text(detail) if detail and not detail.get("rel") else ""
        events.append(
            CalendarEvent(
                title=text(cells[1]) or text(cells[2]) or "-",
                period=_period(days[0], days[-1]),
                description=comment or None,
                kind_raw=text(cells[2]) or None,
                source_ref=_ref(str(row["rel"])),
            )
        )
    return events


def parse_calendar_array(html: str) -> list[CalendarEvent] | None:
    """The page script's literal event array, or None when the page has none."""
    # The array lives in a script; read it before anything strips scripts. Never evaluate it.
    found = _ARRAY.search(html)
    if not found:
        return None
    try:
        items, _ = json.JSONDecoder().raw_decode(html, found.end())
    except ValueError:
        raise LayoutError(_LAYOUT) from None
    return _from_array(items)


def parse_calendar(html: str) -> list[CalendarEvent]:
    """Events of a calendar page (kalendarz): the script's event array, else the table."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    events = parse_calendar_array(html)
    return _from_table(soup) if events is None else events


def parse_calendar_event(html: str) -> tuple[str, str | None]:
    """Title and body lines of an event detail response (szczegóły wydarzenia)."""
    if not html.strip():
        raise LayoutError(
            "The school returned an empty detail response for this event. Try again later."
        )
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    for link in soup.select("a.zamknij"):
        link.decompose()
    heading = soup.find("h1")
    title = ""
    if heading:
        for small in heading.find_all("small"):  # who entered it, when: not the title
            small.decompose()
        title = text(heading)
        heading.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    lines = (" ".join(line.split()) for line in soup.get_text(" ").split("\n"))
    body = "\n".join(line for line in lines if line)
    if not title:
        raise LayoutError(_LAYOUT)
    return title, body or None
