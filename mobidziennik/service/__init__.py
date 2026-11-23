"""Cache-or-fetch per section: the only package that joins client, parsers and store."""

from datetime import UTC, datetime

from ..client import Session
from ..config import Settings
from ..models import GradesResponse
from ..parsers.grades import parse_grades
from ..store import Store
from .announcements import AnnouncementsMixin
from .attachments import AttachmentsMixin, safe_name
from .attendance import AttendanceMixin
from .behavior import BehaviorMixin
from .calendar import CalendarMixin
from .context import ContextMixin
from .core import TTL, Cached, WithSubjects
from .exams import ExamsMixin
from .files import FilesMixin
from .grades import GradesMixin
from .homework import HomeworkMixin
from .messages import MessagesMixin
from .overview import OverviewMixin
from .timetable import NoSuchWeek, TimetableMixin

__all__ = [
    "TTL",
    "Cached",
    "NoSuchWeek",
    "Service",
    "WithSubjects",
    "get_grades",
    "open_service",
    "safe_name",
]


class Service(
    GradesMixin,
    ContextMixin,
    OverviewMixin,
    AttendanceMixin,
    TimetableMixin,
    MessagesMixin,
    HomeworkMixin,
    ExamsMixin,
    AnnouncementsMixin,
    BehaviorMixin,
    CalendarMixin,
    FilesMixin,
    AttachmentsMixin,
):
    """One method per section; each section lives in its own module."""


def open_service(settings: Settings) -> Service:
    """The service for the configured school, with its store under `data_dir`."""
    return Service(
        Session(settings),
        Store(settings.data_dir / "mobi.sqlite"),
        files_dir=settings.data_dir / "files",
    )


def get_grades(origin: str, username: str, password: str) -> GradesResponse:
    """Fetch current grades; owns and closes its in-memory HTTP session."""
    with Session(Settings(base_url=origin, login=username, password=password)) as session:
        grades = parse_grades(session.get("/mobile/oceny"))
    return GradesResponse(source=origin, observed_at=datetime.now(UTC), grades=grades)
