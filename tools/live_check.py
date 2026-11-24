"""Live acceptance run: every tool once against the real account. Not shipped, never in CI.

Usage: uv run --env-file .env python tools/live_check.py [--message-id ID]

Starts the server in-process with the MOBI_* settings, calls every tool once with default
arguments and once with a narrowing filter, and writes plan/T21-result.md with counts only:
pass or fail, characters, seconds, and the first 40 characters of an error. Tool output is
never written or printed. get_message runs only for the one ID given, because opening a
message marks it as read. Every request goes through ReadOnlyGuard, which refuses any write
before it is sent. The store is a temporary folder, so the owner's data folder is untouched.
Each default call passes refresh=True, so its time is a fetch from the school, not a read of
what get_context or get_overview already stored; the narrowing call is served from the store.
"""

import argparse
import asyncio
import logging
import re
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import httpx
from mcp import Client
from mcp.types import TextContent

from mobidziennik import server
from mobidziennik.client import ALLOWED_POST_PATHS, Session
from mobidziennik.config import Settings
from mobidziennik.errors import MobiError
from mobidziennik.service import Service
from mobidziennik.store import Store

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LIMIT = 4000  # characters; a longer default output is a defect (task T21)
ERROR_CHARS = 40
NO_REFRESH = {"download_attachment", "read_attachment"}  # they keep the saved file
TOOLS = (
    "get_context",
    "get_overview",
    "list_grades",
    "get_attendance",
    "get_timetable",
    "list_messages",
    "get_message",
    "list_homework",
    "get_homework",
    "list_exams",
    "list_calendar",
    "get_calendar_event",
    "list_announcements",
    "list_behavior",
    "list_files",
    "download_attachment",
    "read_attachment",
)


class ReadOnlyGuard(httpx.BaseTransport):
    """Sends GETs, the login POST and the read-only form POSTs; refuses anything else unsent."""

    def __init__(self, inner: httpx.BaseTransport, login: str) -> None:
        self._inner = inner
        self._login = login
        self.posts: list[str] = []  # path of every POST sent; the login as "login"
        self.refused: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            if path in ALLOWED_POST_PATHS:
                self.posts.append(path)
            elif self._is_login(request):
                self.posts.append("login")
            else:
                self._refuse(request)
        elif request.method != "GET":
            self._refuse(request)
        return self._inner.handle_request(request)

    def _is_login(self, request: httpx.Request) -> bool:
        # A password-change form also has `haslo`; only the login form also carries the login.
        form = dict(parse_qsl(request.content.decode(errors="replace")))
        return "haslo" in form and form.get("login") == self._login

    def _refuse(self, request: httpx.Request) -> None:
        self.refused.append(f"{request.method} {request.url.path}")
        raise MobiError(f"live_check refused {request.method} {request.url.path}: not read-only.")

    def close(self) -> None:
        self._inner.close()


@dataclass
class Row:
    tool: str
    call: str  # "default", or the name of the narrowing filter
    ok: bool | None  # None: skipped
    chars: int
    seconds: float
    note: str = ""  # cut error text, skip reason or image count; never tool output


def short_error(text: str) -> str:
    return re.sub(r"^Error executing tool \w+: ", "", text)[:ERROR_CHARS]


def judge(text: str, is_error: bool, images: int) -> tuple[bool, str]:
    """Pass or fail, and the note for the report; never any of the tool's own output."""
    if is_error:
        return False, short_error(text)
    if broken := text.count("unavailable ("):  # get_context, get_overview: a part failed
        return False, f"{broken} part(s) unavailable"
    return True, f"+{images} image" if images else ""


def first_id(text: str, prefix: str = "") -> str | None:
    """The ID of the first listed row (rows start with their ID, then ' | ')."""
    for line in text.splitlines():
        key = line.split(" | ", 1)[0]
        if " | " in line and key != "-" and key.startswith(prefix):
            return key
    return None


async def calls(today: date, message_id: str | None) -> list[Row]:
    rows: list[Row] = []

    def day(offset: int) -> str:
        return (today + timedelta(days=offset)).isoformat()

    def skip(tool: str, label: str, reason: str) -> None:
        rows.append(Row(tool, label, None, 0, 0.0, f"skipped: {reason}"))

    async with Client(server.mcp) as client:

        async def call(tool: str, label: str, arguments: dict[str, Any]) -> str:
            """The tool's text, for the next calls' IDs; only counts go into the row."""
            if label == "default" and tool not in NO_REFRESH:
                # Earlier calls fill the store; refresh makes the time a fetch, not a store read.
                arguments = {**arguments, "refresh": True}
            start = time.perf_counter()
            try:
                result = await client.call_tool(tool, arguments)
                text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
                images = sum(1 for c in result.content if not isinstance(c, TextContent))
                failed = bool(result.is_error)
            except Exception as error:  # a protocol error is a failed call, not a crashed run
                text, failed, images = f"{type(error).__name__}: {error}", True, 0
            seconds = time.perf_counter() - start
            ok, note = judge(text, failed, images)
            rows.append(Row(tool, label, ok, len(text), seconds, note))
            return text

        async def detail(tool: str, listed: str, prefix: str, narrow: bool) -> None:
            id = first_id(listed, prefix)
            if id is None:
                skip(tool, "default", "no ID listed")
                return
            await call(tool, "default", {"id": id})
            if narrow:
                await call(tool, "max_chars", {"id": id, "max_chars": 200})

        context = await call("get_context", "default", {})
        subjects = [s for s in context.splitlines() if s.startswith("Subjects: ")]
        subject = subjects[0].removeprefix("Subjects: ").split(", ")[0] if subjects else ""
        listed: dict[str, str] = {}
        for tool, label, arguments in (
            ("get_overview", "since", {"since": day(-3)}),
            ("list_grades", "subject", {"subject": subject} if subject else None),
            ("get_attendance", "status", {"status": "absent"}),
            ("get_timetable", "date", {"date": day(0), "include_substitutions": False}),
            ("list_messages", "unread_only", {"unread_only": True}),
            ("list_homework", "due_from", {"due_from": day(0)}),
        ):
            listed[tool] = await call(tool, "default", {})
            if arguments is None:
                skip(tool, label, "get_context listed no subject")
            else:
                await call(tool, label, arguments)
        if message_id:
            await call("get_message", "default", {"id": message_id})
            await call("get_message", "max_chars", {"id": message_id, "max_chars": 200})
        else:
            skip("get_message", "default", "no --message-id")
        await detail("get_homework", listed["list_homework"], "", narrow=True)
        for tool, label, arguments in (
            ("list_exams", "from_ to", {"from_": day(0), "to": day(14)}),
            ("list_calendar", "from_ to", {"from_": day(0), "to": day(6)}),
            ("list_announcements", "from_", {"from_": day(-30)}),
            ("list_behavior", "from_", {"from_": day(-90)}),
            # After get_message and get_homework, so their attachments are listed too.
            ("list_files", "query", {"query": "pdf"}),
        ):
            listed[tool] = await call(tool, "default", {})
            await call(tool, label, arguments)
        await detail("get_calendar_event", listed["list_calendar"], "", narrow=False)
        await detail("download_attachment", listed["list_files"], "att:", narrow=False)
        await detail("read_attachment", listed["list_files"], "att:", narrow=True)
    return rows


def live_run(
    settings: Settings,
    guard: ReadOnlyGuard,
    data_dir: Path,
    message_id: str | None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[Row]:
    """Every tool through the in-process server, with all requests sent through `guard`."""
    session = Session(settings, transport=guard)
    store = Store(data_dir / "mobi.sqlite")
    svc = Service(session, store, clock, files_dir=data_dir / "files")
    original = server.service
    setattr(server, "service", lambda: svc)  # noqa: B010 - the server reads this module global
    try:
        return asyncio.run(calls(svc.today(), message_id))
    finally:
        setattr(server, "service", original)  # noqa: B010
        session.close()
        store.close()


def report(rows: list[Row], guard: ReadOnlyGuard) -> str:
    run = [r for r in rows if r.ok is not None]
    passed = sum(1 for r in run if r.ok)
    detail = guard.posts.count("/dziennik/ajaxkalendarzklasowy")
    check = (
        f"Read-only check: FAILED ({', '.join(guard.refused)})"
        if guard.refused
        else f"Read-only check: passed ({guard.posts.count('login')} login POST, "
        f"{detail} POST to /dziennik/ajaxkalendarzklasowy, no other write)"
    )
    lines = [
        "# T21 live acceptance result",
        "",
        f"Run {datetime.now(UTC):%Y-%m-%d %H:%M} UTC with mobi-mcp {version('mobi-mcp')}.",
        "Counts only: no tool output is stored here.",
        "",
        check,
        f"Passed: {passed} of {len(run)} calls",
        f"Skipped: {len(rows) - len(run)}",
        "",
        "| Tool | Call | Result | Characters | Seconds | Note |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        notes = [r.note] if r.note else []
        if r.call == "default" and r.chars > DEFAULT_LIMIT:
            notes.insert(0, f"over {DEFAULT_LIMIT}")
        note = "; ".join(notes).replace("|", "/").replace("\n", " ")
        result = {True: "pass", False: "FAIL", None: "skip"}[r.ok]
        lines.append(f"| {r.tool} | {r.call} | {result} | {r.chars} | {r.seconds:.2f} | {note} |")
    lines += [
        "",
        "## Questions from claude.ai (filled in by the owner)",
        "",
        "Question in your own words; answer right, wrong or oversized; what was wrong.",
        "",
        *(f"{n}. " for n in range(1, 6)),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live acceptance run (task T21).")
    parser.add_argument(
        "--message-id", help="The one message get_message opens; it becomes read on the server."
    )
    parser.add_argument("--out", type=Path, default=ROOT / "plan" / "T21-result.md")
    args = parser.parse_args(argv)
    logging.disable(logging.CRITICAL)  # library logs could quote page text
    try:
        settings = Settings.from_env()
    except MobiError as error:
        raise SystemExit(str(error)) from None
    guard = ReadOnlyGuard(httpx.HTTPTransport(), settings.login)
    with tempfile.TemporaryDirectory() as tmp:
        rows = live_run(settings, guard, Path(tmp), args.message_id)
    args.out.write_text(report(rows, guard))
    failed = [f"{r.tool} {r.call}" for r in rows if r.ok is False]
    print(f"{len(failed)} failed call(s): {', '.join(failed) or 'none'}.")
    print("Read-only check: " + ("FAILED" if guard.refused else "passed") + f". Wrote {args.out}.")
    return 1 if failed or guard.refused else 0


if __name__ == "__main__":
    sys.exit(main())
