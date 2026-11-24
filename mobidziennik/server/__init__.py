# Importing the section modules registers their tools; this order is the tool list order.
# isort: off
from . import (
    context,
    overview,
    grades,
    attendance,
    timetable,
    messages,
    homework,
    exams,
    announcements,
    behavior,
    calendar,
    files,
)

# isort: on
from .app import http_app, main
from .core import mcp

__all__ = [
    "announcements",
    "attendance",
    "behavior",
    "calendar",
    "context",
    "exams",
    "files",
    "grades",
    "homework",
    "http_app",
    "main",
    "mcp",
    "messages",
    "overview",
    "timetable",
]
