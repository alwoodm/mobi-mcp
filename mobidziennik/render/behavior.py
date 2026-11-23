"""Behavior rows."""

from datetime import date
from typing import get_args

from ..models import (
    BehaviorEntry,
)
from .common import preview

BEHAVIOR_KINDS: tuple[str, ...] = get_args(BehaviorEntry.model_fields["kind"].annotation)


def behavior_day(entry: BehaviorEntry) -> date | None:
    return entry.entered_at.date() if entry.entered_at else None


def behavior_line(entry: BehaviorEntry) -> str:
    points = f"{entry.points.normalize():f}" if entry.points is not None else "-"
    fields = (
        behavior_day(entry) or "-",
        entry.kind_raw,
        f"points {points}",
        entry.author.name if entry.author else "-",
        preview(entry.body_text),
    )
    return " | ".join(str(f) for f in fields)
