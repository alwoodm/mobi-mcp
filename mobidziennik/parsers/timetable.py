import re
from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..errors import MobiError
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
_STATUS: dict[str, tuple[str, Literal["planned", "held", "cancelled", "unknown"]]] = {
    "pz": ("plan", "planned"),
    "lo": ("odwołana", "cancelled"),
    "lz": ("zastępstwo", "unknown"),
}


def _soup(html: str, what: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    if soup.select_one("#content") is None:
        raise MobiError(_LAYOUT.format(what))
    return soup


def _day(title: str) -> date:
    match = _DATE.search(title)
    try:
        if match and match[2] in MONTHS:
            return date(int(match[3]), MONTHS[match[2]], int(match[1]))
    except ValueError:
        pass
    raise MobiError(_LAYOUT.format("timetable"))


def _clock(day: date, hour: str, minute: str) -> datetime:
    return datetime.combine(day, time(int(hour), int(minute)), _TZ)


def parse_timetable_weeks(html: str) -> list[date]:
    """The Mondays offered by `select[name=tydzien]`: the only valid values of `tydzien`."""
    options = _soup(html, "timetable").select("select[name=tydzien] option")
    try:
        weeks = [date.fromisoformat(str(o.get("value"))) for o in options]
    except ValueError:
        raise MobiError(_LAYOUT.format("timetable")) from None
    if not weeks:
        raise MobiError(_LAYOUT.format("timetable"))
    return weeks


def parse_timetable_week_start(html: str) -> date:
    """The week the page shows, from the selected option (not the requested URL)."""
    option = _soup(html, "timetable").select_one("select[name=tydzien] option[selected]")
    try:
        return date.fromisoformat(str(option.get("value") if option else ""))
    except ValueError:
        raise MobiError(_LAYOUT.format("timetable")) from None


def parse_timetable_week(html: str) -> list[TimetableEntry]:
    """Lessons of one week of the basic plan; free days and empty weeks give no rows."""
    soup = _soup(html, "timetable")
    grid = soup.select_one("div.plansc")
    if grid is None or not (heads := grid.select("div.plansc_top > div")):
        raise MobiError(_LAYOUT.format("timetable"))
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
        # The sr-only span repeats the text of the box unabbreviated and without markup tricks.
        hidden = box.select_one("span.sr-only")
        if hidden is None:
            raise MobiError(_LAYOUT.format("timetable"))
        lines = [s.strip() for s in hidden.stripped_strings]
        left = re.search(r"left:\s*(\d+(?:\.\d+)?)%", str(box.get("style")))
        column = int(float(left[1]) // (100 / len(days))) if left else len(days)
        if column >= len(days):
            raise MobiError(_LAYOUT.format("timetable"))
        day = days[column]
        found = next(((i, m) for i, s in enumerate(lines) if (m := _TIMES.fullmatch(s))), None)
        if found is None or not classes or len(lines) < found[0] + 2:
            raise MobiError(_LAYOUT.format("timetable"))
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


def parse_substitutions(html: str) -> list[Substitution]:
    """Substitutions (zastępstwa). Only the empty page is known; any other layout is an error."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    content = soup.select_one("#content")
    empty = re.search(r"\bBrak\b.*zastępstw", text(content)) if content else None
    if content and empty and not content.select_one("table, tr"):
        return []
    # No saved page has rows yet, so a table's columns cannot be known.
    raise MobiError(_LAYOUT.format("substitutions"))
