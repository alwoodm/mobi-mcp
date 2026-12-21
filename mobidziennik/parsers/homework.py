import re
from datetime import date, datetime
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from ..errors import LayoutError
from ..models import (
    AllDayPeriod,
    Assignment,
    Attachment,
    NamedRef,
    SourceRef,
    Submission,
    TimedPeriod,
)
from ..normalization import MONTHS
from .grades import logged_in, text
from .messages import plain

_LIST_LAYOUT = "The homework list has an unknown layout; the parser needs an update."
_DETAIL_LAYOUT = "The homework page has an unknown layout; the parser needs an update."
_NO_HOMEWORK = "Brak zadań domowych."
_DATE = re.compile(r"(\d{1,2}) (\w+) (\d{4})")
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_SIZE = re.compile(r"\(([\d.]+) (B|KB|MB|GB)\)")
_UNITS = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}
_DETAIL_PATH = "/dziennik/wyslijzadanie/"
_ZONE = ZoneInfo("Europe/Warsaw")
_ATTACHMENT_KEYS = (
    ["id_zadania", "uczen", "zalacznik"],
    ["id_rozwiazania", "uczen", "zalacznik_rozwiazania"],
)


def _day(value: str) -> date | None:
    found = _DATE.search(value)
    if not found or found[2] not in MONTHS:
        return None
    return date(int(found[3]), MONTHS[found[2]], int(found[1]))


def _moment(value: str) -> datetime | None:
    """A date with the first clock time after it, in the school's time zone."""
    day, rest = _day(value), _DATE.split(value, maxsplit=1)[-1]
    clock = _CLOCK.search(rest)
    if day is None or clock is None:
        return None
    hour, minute, second = int(clock[1]), int(clock[2]), int(clock[3] or 0)
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=_ZONE)


def _due(cell: Tag) -> AllDayPeriod | TimedPeriod | None:
    value = text(cell)
    day = _day(value)
    if day is None:
        return None
    times = _CLOCK.findall(value)
    if not times:
        return AllDayPeriod(start=day, end=day)

    def at(t: tuple[str, str, str]) -> datetime:
        return datetime(day.year, day.month, day.day, int(t[0]), int(t[1]), tzinfo=_ZONE)

    return TimedPeriod(start=at(times[0]), end=at(times[1]) if len(times) > 1 else None)


def _digits(value: str) -> bool:
    return value.isascii() and value.isdigit()


def _no_homework(soup: BeautifulSoup) -> bool:
    """Whether the page shows the "no homework" notice in place of the table."""
    content = soup.select_one("#content")
    if content is None or content.select_one("table"):
        return False
    return any(s.strip() == _NO_HOMEWORK for s in content.find_all(string=True, recursive=False))


def parse_homework_list(html: str) -> tuple[list[Assignment], str | None]:
    """The rows of a task list page and the href of the next archive page, if any."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    if _no_homework(soup):
        return [], None
    table = soup.select_one("#content table.spis")
    if table is None or "Termin wykonania zadania" not in text(table.select_one("tr.naglowek")):
        raise LayoutError(_LIST_LAYOUT)
    rows: list[Assignment] = []
    for row in table.select("tr.podswietl"):
        cells = row.find_all("td", recursive=False)
        ident, student = str(row.get("id_zadania", "")), str(row.get("uczen", ""))
        if len(cells) != 6 or not _digits(ident) or not _digits(student):
            raise LayoutError(_LIST_LAYOUT)
        archived = row.has_attr("strona_ucznia")
        query = f"id_zadania={ident}&uczen={student}&o=zadaniadomowe"
        if archived:
            page = str(row["strona_ucznia"])
            if not _digits(page):
                raise LayoutError(_LIST_LAYOUT)
            query += f"&strona={page}"
        tip = cells[2].find("span")
        names: list[Tag] = list(tip.select("strong")) if isinstance(tip, Tag) else []
        done = cells[5].find("img")
        rows.append(
            Assignment(
                source_ref=SourceRef(
                    origin="mobidziennik",
                    namespace="homework",
                    scope_key="archive" if archived else "current",
                    source_key=ident,
                ),
                title=text(cells[3]) or "-",
                subject=NamedRef(name=text(cells[1])) if text(cells[1]) else None,
                author=NamedRef(name=text(names[0])) if names else None,
                due=_due(cells[0]),
                assigned_at=_moment(text(names[1])) if len(names) > 1 else None,
                status_raw=str(done.get("alt")) if isinstance(done, Tag) else None,
                detail_href=f"{_DETAIL_PATH}?{query}",
            )
        )
    current = soup.select_one(".stronnicowanie a.button-current")
    following = current.find_next_sibling("a") if current else None
    href = following.get("href") if following else None
    return rows, str(href) if href else None


def _attachment(link: Tag) -> Attachment:
    parts = urlsplit(str(link.get("href", "")))
    query = parse_qsl(parts.query, keep_blank_values=True)
    # Exactly these keys, digits only: any other key may be a write variant.
    # A file of the task, or a file the student sent with an answer.
    if (
        parts.path != _DETAIL_PATH
        or sorted(k for k, _ in query) not in _ATTACHMENT_KEYS
        or not all(_digits(v) for _, v in query)
    ):
        raise LayoutError(_DETAIL_LAYOUT)
    size = link.find("small")
    shown = _SIZE.search(text(size)) if isinstance(size, Tag) else None
    if isinstance(size, Tag):
        size.extract()
    return Attachment(
        source_ref=SourceRef(
            origin="mobidziennik",
            namespace="homework_attachment",
            scope_key="homework",
            source_key=f"{parts.path}?{parts.query}",
        ),
        filename=text(link),
        # Limitation: the page rounds sizes ("159.11 KB"), so the byte count is approximate.
        size_bytes=round(float(shown[1]) * _UNITS[shown[2]]) if shown else None,
    )


def _body(cell: Tag) -> tuple[str | None, bool]:
    """Plain text of a content cell and whether it holds an iframe the page does not include."""
    frames = cell.select("iframe")
    for frame in frames:
        frame.extract()
    return plain(cell) or None, bool(frames)


def _files(cell: Tag) -> list[Attachment]:
    return [_attachment(a) for a in cell.select("a.link1")]


def _fields(table: Tag) -> dict[str, Tag]:
    """Value cell of each row, by its label (a row's first cell)."""
    found: dict[str, Tag] = {}
    for row in table.select("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) == 2:
            found.setdefault(text(cells[0]), cells[1])
    return found


def parse_homework_detail(html: str) -> tuple[Assignment, list[Submission]]:
    """The task and its existing answers; the new-answer editor is ignored, never read."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    tables = soup.select("#content table.spis")
    fields = _fields(tables[0]) if tables else {}
    body = fields.get("Treść zadania:")
    if body is None or "Termin wykonania zadania:" not in fields:
        raise LayoutError(_DETAIL_LAYOUT)
    description, incomplete = _body(body)
    # Row labels such as "<name> wysłano zadanie:" and the status row are partly masked.
    done = next(
        (
            text(cells[1])
            for row in tables[0].select("tr")
            if (cells := row.find_all(["td", "th"], recursive=False))
            and len(cells) == 2
            and cells[0].select_one("a.info")
        ),
        None,
    )
    entered = text(fields.get("Wpisał(a):"))
    author = entered.rpartition(",")[0] if "," in entered else entered
    for_task = fields.get("Załączniki:")
    due_cell = fields["Termin wykonania zadania:"]
    subject = text(fields.get("Przedmiot:"))
    first_line = (description or "-").splitlines()[0]
    task = Assignment(
        title=first_line[:80],
        description=description,
        subject=NamedRef(name=subject) if subject else None,
        author=NamedRef(name=" ".join(author.split())) if author.strip() else None,
        due=_due(due_cell),
        assigned_at=_moment(entered),
        attachments=_files(for_task) if for_task else [],
        content_incomplete=incomplete,
        status_raw=done,
    )
    answers: list[Submission] = []
    for table in tables[1:]:
        values = _fields(table)
        content = values.get("Treść:")
        if content is None:
            raise LayoutError(_DETAIL_LAYOUT)
        reply, frame = _body(content)
        task.content_incomplete = bool(task.content_incomplete or frame)
        rows = table.select("tr")
        stamp = next((r for r in rows if r.select_one("td:nth-of-type(2) a.info")), None)
        sent = stamp.select_one("a.info span") if stamp else None
        files = values.get("Załączniki:")
        answers.append(
            Submission(
                assignment=SourceRef(
                    origin="mobidziennik",
                    namespace="homework",
                    scope_key="detail",
                    source_key="-",
                ),
                body_text=reply,
                submitted_at=_moment(text(sent)) if sent else None,
                attachments=_files(files) if files else [],
            )
        )
    return task, answers
