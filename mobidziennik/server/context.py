from importlib.metadata import version

from .. import render
from ..errors import MobiError
from . import core
from .core import READ_ONLY, Refresh, mcp, school_errors

DISCLAIMER = (
    "Unofficial: not affiliated with WizjaNet. Educational; for the user's own account only."
)
SECTIONS = (
    "grades (list_grades)",
    "attendance (get_attendance)",
    "timetable (get_timetable)",
    "messages (list_messages, get_message)",
    "homework (list_homework, get_homework)",
    "exams (list_exams)",
    "calendar (list_calendar, get_calendar_event)",
    "announcements (list_announcements)",
    "behavior (list_behavior)",
    "files (list_files, download_attachment, read_attachment)",
)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def get_context(refresh: Refresh = False) -> str:
    """Show the account context: student, school, current term, subjects (przedmioty),
    teachers (nauczyciele), the sections that have tools, today's date and the disclaimer.
    Call this first: it lists the valid subject names for the filters of the other tools."""
    svc = core.service()
    today = svc.today()
    lines: list[str] = []
    fetched_at, stale = None, False
    try:
        (info, *_), fetched_at, stale = svc.context(refresh)
        if info.student:
            lines.append(f"Student: {info.student}")
        lines += [f"{k}: {v}" for k, v in (("School", info.school), ("Term", info.term)) if v]
    except MobiError as error:
        lines.append(f"Student: unavailable ({error})")
        fetched_at = None
    lines += [f"Today: {today} (Europe/Warsaw)", f"Server: mobi-mcp {version('mobi-mcp')}"]
    teachers: set[str] = set()
    try:
        (grades, _, _), subjects = svc.grades(None, refresh)
        teachers |= {g.teacher for g in grades if g.teacher}
        lines.append("Subjects: " + ", ".join(subjects))
    except MobiError as error:
        lines.append(f"Subjects: unavailable ({error})")
    try:
        entries, _, _ = svc.timetable_week(today, refresh)
        teachers |= {e.teacher.name for e in entries if e.teacher}
    except MobiError:
        pass  # the grades already name most teachers; the timetable only adds some
    if teachers:
        # Grades say "first last", the timetable "last first": one person, one entry.
        people = {frozenset(name.casefold().split()): name for name in sorted(teachers)}
        lines.append("Teachers: " + ", ".join(sorted(people.values())))
    lines += ["Sections: " + "; ".join(SECTIONS), DISCLAIMER]
    if fetched_at:
        lines.append(render.freshness(fetched_at, stale))
    return "\n".join(lines)
