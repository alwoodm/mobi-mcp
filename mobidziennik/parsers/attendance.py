import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from ..errors import LayoutError
from ..models import (
    AttendanceCount,
    AttendanceRecord,
    AttendanceStatus,
    AttendanceSummary,
    CollectionScope,
    Lesson,
    NamedRef,
    SourceRef,
    TimedPeriod,
)
from .grades import logged_in, text

_LAYOUT = "The {} page has an unknown layout; the parser needs an update."
_TZ = ZoneInfo("Europe/Warsaw")
_TIMES = re.compile(r"(\d\d):(\d\d) - (\d\d):(\d\d)")
# Summary columns inside one period group: (header must contain, kind); None = not a status.
_COLUMNS = ("Obecny", "Spóźnienie", "Zwolnienie", "uspr.", None, None, "Frekwencja w %")
_KINDS = ("present", "late", "exempt", "excused", "absent")


def _kind(label: str) -> str:
    """Status kind from the legend wording; the CSS has no class, colour is never used."""
    words = label.casefold()
    for needle, kind in (
        ("nieusprawiedliwion", "absent"),
        ("usprawiedliwion", "excused"),
        ("nieobecno", "absent"),
        ("obecno", "present"),
        ("spóźni", "late"),
        ("zwolni", "exempt"),
    ):
        if needle in words:
            return kind
    return "unknown"


def _soup(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    return soup


def _span(cell: Tag) -> int:
    return int(str(cell.get("colspan") or 1))


def _number(cell: Tag) -> int | None:
    value = text(cell)
    try:
        return int(value) if value else None
    except ValueError:
        raise LayoutError(_LAYOUT.format("attendance summary")) from None


def _tooltip(cell: Tag) -> str:
    """The long header word: the title (original-title once a browser script ran), as text."""
    tip = str(cell.get("title") or cell.get("original-title") or "")
    return " ".join(BeautifulSoup(tip, "html.parser").stripped_strings)


def parse_attendance_summary(html: str) -> list[AttendanceSummary]:
    """Rows of /dziennik/statystykafrekwencji per period (I okres, II okres, Cały rok);
    the total of each period has no subject."""
    soup = _soup(html)
    table = soup.select_one("table.frekwencja")
    if table is None:
        raise LayoutError(_LAYOUT.format("attendance summary"))
    heads = table.select("tr:nth-of-type(1) > th")
    subheads = table.select("tr:nth-of-type(2) > th")
    groups: list[tuple[str, list[Tag]]] = []
    start = 0
    for head in heads:
        span = _span(head)
        groups.append((text(head), subheads[start : start + span]))
        start += span
    labels = [label for label, _ in groups]
    if "Cały rok" not in labels or len(set(labels)) != len(labels) or start != len(subheads):
        raise LayoutError(_LAYOUT.format("attendance summary"))
    for _, columns in groups:
        if len(columns) != len(_COLUMNS) or any(
            want and want not in f"{text(col)} {_tooltip(col)}"
            for want, col in zip(_COLUMNS, columns, strict=True)
        ):
            raise LayoutError(_LAYOUT.format("attendance summary"))
    summaries: list[AttendanceSummary] = []
    for row in table.select("tr[class^=komorka]"):
        cells = row.select(":scope > td")
        if len(cells) != 1 + len(subheads):
            raise LayoutError(_LAYOUT.format("attendance summary"))
        name = text(cells[0])
        start = 1
        for label, columns in groups:
            group, start = cells[start : start + len(columns)], start + len(columns)
            counts = [
                AttendanceCount(
                    status=AttendanceStatus(label=_tooltip(col) or text(col), kind=kind),  # type: ignore[arg-type]
                    count=count,
                )
                for col, cell, kind in zip(columns, group, _KINDS, strict=False)
                if (count := _number(cell)) is not None
            ]
            try:
                raw = text(group[6]).replace(",", ".")
                percentage = Decimal(raw) if raw else None
            except InvalidOperation:
                raise LayoutError(_LAYOUT.format("attendance summary")) from None
            summaries.append(
                AttendanceSummary(
                    scope=CollectionScope(module="attendance", filter_description=label),
                    subject=None if name == "Podsumowanie" else NamedRef(name=name),
                    reported_percentage=percentage,
                    counts=counts,
                    reported_denominator=_number(group[5]),
                )
            )
    if sum(s.subject is None for s in summaries) != len(groups):
        raise LayoutError(_LAYOUT.format("attendance summary"))
    return summaries


def _legend(soup: BeautifulSoup) -> dict[str, str]:
    box = next((d for d in soup.select("div.okienko_informacyjne") if "Legenda" in text(d)), None)
    items = box.select_one("span") if box else None
    entries = [e.strip().rstrip(",") for e in items.stripped_strings] if items else []
    legend = {e.split(" ", 1)[0]: e.split(" ", 1)[1] for e in entries if " " in e}
    if not legend:
        raise LayoutError(_LAYOUT.format("attendance"))
    return legend


def parse_attendance_week(html: str) -> list[AttendanceRecord]:
    """Lessons of one week that carry a status mark; empty slots and future lessons are skipped."""
    soup = _soup(html)
    # The page splits the week into several tables with the same id (Monday to Thursday, then
    # the rest), so every one of them is read.
    tables = soup.select("table#obecnosci_tabela")
    if not tables:
        raise LayoutError(_LAYOUT.format("attendance"))
    legend = _legend(soup)
    days: list[date] = []
    slots: list[Tag] = []
    marks: list[Tag] = []
    for table in tables:
        rows = table.select("tr")
        if len(rows) != 3:
            raise LayoutError(_LAYOUT.format("attendance"))
        for head in rows[0].select(":scope > td")[1:]:
            try:
                day = date.fromisoformat(str(head.get("rel")))
            except ValueError:
                raise LayoutError(_LAYOUT.format("attendance")) from None
            days += [day] * _span(head)
        # A day without lessons is one wide cell: repeat it so the columns still line up.
        slots += [cell for cell in rows[1].select(":scope > td")[1:] for _ in range(_span(cell))]
        marks += [cell for cell in rows[2].select(":scope > td")[1:] for _ in range(_span(cell))]
    if not (len(days) == len(slots) == len(marks)):
        raise LayoutError(_LAYOUT.format("attendance"))
    records: list[AttendanceRecord] = []
    for day, slot, mark in zip(days, slots, marks, strict=True):
        code = text(mark)
        if not code:
            continue
        link, subject = slot.select_one("a.info"), slot.select_one("strong")
        times = _TIMES.search(text(slot))
        if code not in legend:
            raise LayoutError(
                f'Attendance mark "{code}" is not in the legend of the page; '
                "the parser needs an update."
            )
        if link is None or subject is None or times is None:
            raise LayoutError(
                "A status mark sits on a slot without a lesson; the parser needs an update."
            )
        number = str(link.find(string=True, recursive=False) or "").strip()
        h1, m1, h2, m2 = map(int, times.groups())
        period = TimedPeriod(
            start=datetime.combine(day, time(h1, m1), _TZ),
            end=datetime.combine(day, time(h2, m2), _TZ),
        )
        records.append(
            AttendanceRecord(
                source_ref=SourceRef(
                    origin="mobidziennik",
                    namespace="attendance",
                    scope_key=day.isoformat(),
                    source_key=f"{day}|{number}",  # the page has no ID: date and slot are stable
                    identity_kind="composite",
                ),
                status_raw=code,
                lesson=Lesson(
                    subject=NamedRef(name=text(subject)), period=period, lesson_number=number
                ),
                attendance_status=AttendanceStatus(
                    label=legend[code],
                    code=code,
                    kind=_kind(legend[code]),  # type: ignore[arg-type]
                ),
            )
        )
    return records


def parse_attendance_mondays(html: str) -> set[date]:
    """Every week the page offers: the weeks of the school year."""
    options = _soup(html).select("select[name=data_poniedzialek] option")
    try:
        return {date.fromisoformat(str(option.get("value"))) for option in options}
    except ValueError:
        raise LayoutError(_LAYOUT.format("attendance")) from None


def parse_attendance_week_start(html: str) -> date:
    """Monday of the week the page shows, from the selected option (not the requested URL)."""
    option = _soup(html).select_one("select[name=data_poniedzialek] option[selected]")
    try:
        return date.fromisoformat(str(option.get("value") if option else ""))
    except ValueError:
        raise LayoutError(_LAYOUT.format("attendance")) from None
