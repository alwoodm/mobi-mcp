from typing import Literal

from pydantic import AwareDatetime

from .common import Entity, NamedRef, Period, SourceRef, Text
from .messages import Attachment


class Assignment(Entity):
    title: Text
    description: str | None = None
    subject: NamedRef | None = None
    author: NamedRef | None = None
    due: Period | None = None
    assigned_at: AwareDatetime | None = None
    attachments: list[Attachment] | None = None
    # Relative detail link exactly as built from the list row; never typed by a caller.
    detail_href: str | None = None
    # Part of the text lives in an iframe the saved HTML does not contain.
    content_incomplete: bool | None = None


class Submission(Entity):
    assignment: SourceRef
    student: SourceRef | None = None
    author: NamedRef | None = None
    body_text: str | None = None
    submitted_at: AwareDatetime | None = None
    feedback: str | None = None
    attachments: list[Attachment] | None = None


class AssignmentStudent(Entity):
    assignment: SourceRef
    student: SourceRef
    is_completed: bool | None = None


class Assessment(Entity):
    kind_raw: Text
    # Derived from kind_raw; "other" when the school's word is not one we know.
    kind: Literal["test", "quiz", "other"] = "other"
    period: Period
    subject: NamedRef | None = None
    description: str | None = None
    author: NamedRef | None = None
    announced_at: AwareDatetime | None = None


class CalendarEvent(Entity):
    title: Text
    period: Period
    description: str | None = None
    kind_raw: str | None = None
    related_record: SourceRef | None = None
    is_synthetic: bool | None = None
    # Form fields (typ, uczen, id) for the detail POST, exactly as the list gave them.
    detail_form: dict[str, str] | None = None
