"""Announcement rows."""

from datetime import date

from ..models import (
    Announcement,
)
from .common import preview


def announcement_day(item: Announcement) -> date | None:
    return item.published_at.date() if item.published_at else None


def announcement_line(item: Announcement) -> str:
    fields = (
        announcement_day(item) or "-",
        item.author.name if item.author else "-",
        item.title,
        preview(item.body_text),
    )
    return " | ".join(str(f) for f in fields)
