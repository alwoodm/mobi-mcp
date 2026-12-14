import re
from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..errors import LayoutError
from ..models import NamedRef, SourceRef, Substitution, TimedPeriod, TimetableEntry
from ..normalization import MONTHS
from .grades import logged_in, text

_LAYOUT = "The {} page has an unknown layout; the parser needs an update."
_TZ = ZoneInfo("Europe/Warsaw")
_DATE = re.compile(r"(\d{1,2}) (\w+) (\d{4})")
_TIMES = re.compile(r"(\d\d):(\d\d) - (\d\d):(\d\d)")
# "<class> - <teacher> (<room>)"; a cancelled lesson has only the class.
_WHO = re.compile(r"^(?P<group>.+?)(?: - (?P<teacher>.+?))?(?: \((?P<room>[^)]*)\))?$")
# Box class -> (raw status, model status). Unknown classes stay "unknown" with the class kept.
_STATUS: dict[
    str, tuple[str, Literal["planned", "held", "cancelled", "substituted", "unknown"]]
] = {
    "pz": ("plan", "planned"),
    "lo": ("odwołana", "cancelled"),
    "lz": ("zastępstwo", "substituted"),
}


def _soup(html: str, what: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    if soup.select_one("#content") is None:
        raise LayoutError(_LAYOUT.format(what))
    return soup


def _day(title: str) -> date:
    match = _DATE.search(title)
    try:
        if match and match[2] in MONTHS:
            return date(int(match[3]), MONTHS[match[2]], int(match[1]))
    except ValueError:
        pass
    raise LayoutError(_LAYOUT.format("timetable"))


def _clock(day: date, hour: str, minute: str) -> datetime:
    return datetime.combine(day, time(int(hour), int(minute)), _TZ)


def parse_timetable_weeks(html: str) -> list[date]:
    """The Mondays offered by `select[name=tydzien]`: the only valid values of `tydzien`."""
    options = _soup(html, "timetable").select("select[name=tydzien] option")
    try:
        weeks = [date.fromisoformat(str(o.get("value"))) for o in options]
    except ValueError:
        raise LayoutError(_LAYOUT.format("timetable")) from None
    if not weeks:
        raise LayoutError(_LAYOUT.format("timetable"))
    return weeks


def parse_timetable_week_start(html: str) -> date:
    """The week the page shows, from the selected option (not the requested URL)."""
    option = _soup(html, "timetable").select_one("select[name=tydzien] option[selected]")
    try:
        return date.fromisoformat(str(option.get("value") if option else ""))
    except ValueError:
        raise LayoutError(_LAYOUT.format("timetable")) from None


def parse_timetable_week(html: str) -> list[TimetableEntry]:
    """Lessons of one week of the basic plan; free days and empty weeks give no rows."""
    soup = _soup(html, "timetable")
    grid = soup.select_one("div.plansc")
    if grid is None or not (heads := grid.select("div.plansc_top > div")):
        raise LayoutError(_LAYOUT.format("timetable"))
    days = [_day(str(h.get("title"))) for h in heads]
    numbers = {
        m[0]: text(div.select_one("b"))
        for div in grid.select("div.plansc_godz > div:not(.plansc_godz_zak)")
        if (m := re.match(r"\d\d:\d\d", text(div.select_one("span"))))
    }
    entries: list[TimetableEntry] = []
    for box in grid.select("div.plansc_cnt_w > div.bx"):
        classes = [str(c) for c in box.get_attribute_list("class") if c not in ("bx", "tooltip")]
        if "wyj" in classes:  # hidden by the page's own CSS
            continue
        # The title holds the unabbreviated text as HTML lines; a browser's tooltip script
        # moves it to original-title (the older, browser-saved fixtures).
        tip = str(box.get("title") or box.get("original-title") or "")
        lines = list(BeautifulSoup(tip, "html.parser").stripped_strings)
        left = re.search(r"left:\s*(\d+(?:\.\d+)?)%", str(box.get("style")))
        column = int(float(left[1]) // (100 / len(days))) if left else len(days)
        if column >= len(days):
            raise LayoutError(_LAYOUT.format("timetable"))
        day = days[column]
        found = next(((i, m) for i, s in enumerate(lines) if (m := _TIMES.fullmatch(s))), None)
        if found is None or not classes or len(lines) < found[0] + 2:
            raise LayoutError(_LAYOUT.format("timetable"))
        index, times = found
        subject, who = lines[index + 1], _WHO.match(" ".join(lines[index + 2 :]))
        raw, status = _STATUS.get(classes[0], (classes[0], "unknown"))
        number = numbers.get(f"{times[1]}:{times[2]}")
        teacher = who["teacher"] if who else None
        entries.append(
            TimetableEntry(
                # No page ID; day, start and subject are stable (the bell number may be missing).
                source_ref=SourceRef(
                    origin="mobidziennik",
                    namespace="timetable",
                    scope_key=day.isoformat(),
                    source_key=f"{day}|{times[1]}:{times[2]}|{subject}",
                    identity_kind="composite",
                ),
                status_raw=raw,
                subject=NamedRef(name=subject),
                period=TimedPeriod(
                    start=_clock(day, times[1], times[2]), end=_clock(day, times[3], times[4])
                ),
                lesson_number=number,
                teacher=NamedRef(name=teacher) if teacher else None,
                room=(who["room"] or None) if who else None,
                status=status,
                timetable_type="podstawowy",
            )
        )
    return entries


_SUB_GROUPS = ["Lekcja w planie", "Informacja o zmianie"]
_SUB_HEADER = ["Godziny", "Lekcja", "Lekcja", "Sala", "Data", "Godziny"]


def parse_substitutions(html: str) -> list[Substitution]:
    """Substitutions (zastępstwa): per row the planned hours and lesson, then the change
    (teacher - subject, room, date, hours). The page names no previous teacher or room."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    content = soup.select_one("#content")
    table = content.select_one("table.spis") if content else None
    if content and table is None:
        empty = re.search(r"\bBrak\b.*zastępstw", text(content))
        if empty and not content.select_one("table, tr"):
            return []
    if table is None:
        raise LayoutError(_LAYOUT.format("substitutions"))
    subs: list[Substitution] = []
    header_seen = False
    for row in table.find_all("tr"):
        heads = [text(th) for th in row.find_all("th", recursive=False)]
        cells = [text(td) for td in row.find_all("td", recursive=False)]
        if row.select_one("h2.lekcja_data") and len(cells) == 1 and not heads:
            continue  # the day row; every data row carries its own date
        if heads == _SUB_GROUPS and not cells:
            continue
        if "naglowek" in row.get_attribute_list("class") and heads == _SUB_HEADER and not cells:
            header_seen = True
            continue
        times = _TIMES.fullmatch(cells[5]) if len(cells) == 6 and header_seen else None
        try:
            day = date.fromisoformat(cells[4]) if times and not heads else None
        except ValueError:
            day = None
        if day is None or times is None:
            raise LayoutError(_LAYOUT.format("substitutions"))
        teacher, dash, subject = cells[2].partition(" - ")  # "<teacher> - <subject>"
        if not dash:
            teacher, subject = "", cells[2]
        key = f"{day}|{times[1]}:{times[2]}|{subject}"  # the timetable's key of the new lesson
        subs.append(
            Substitution(
                source_ref=SourceRef(
                    origin="mobidziennik",
                    namespace="substitutions",
                    scope_key=day.isoformat(),
                    source_key=key,
                    identity_kind="composite",
                ),
                lesson=SourceRef(
                    origin="mobidziennik",
                    namespace="timetable",
                    scope_key=day.isoformat(),
                    source_key=key,
                    identity_kind="composite",
                ),
                period=TimedPeriod(
                    start=_clock(day, times[1], times[2]), end=_clock(day, times[3], times[4])
                ),
                planned_lesson=cells[1] or None,
                replacement_teacher=NamedRef(name=teacher) if teacher else None,
                replacement_room=cells[3] or None,
                description=f"{cells[1]} ({cells[0]}) -> {subject}",
            )
        )
    return subs
