from decimal import Decimal
from typing import Literal

from pydantic import Field

from .common import CollectionScope, Count, Entity, Model, NamedRef, SourceRef, Text
from .schedule import Lesson


class AttendanceStatus(Model):
    label: Text
    code: str | None = None
    kind: Literal["present", "absent", "excused", "late", "exempt", "unknown"] = "unknown"


class AttendanceRecord(Entity):
    student: SourceRef | None = None
    lesson: Lesson
    attendance_status: AttendanceStatus
    late_minutes: Count | None = None
    comment: str | None = None


class AttendanceCount(Model):
    status: AttendanceStatus
    count: Count


class AttendanceSummary(Entity):
    scope: CollectionScope
    subject: NamedRef | None = None
    reported_percentage: Decimal | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    counts: list[AttendanceCount] | None = None
    reported_denominator: Count | None = None
