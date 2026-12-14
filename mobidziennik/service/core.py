from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, TypeAdapter

from ..client import Session
from ..errors import MobiError
from ..models import Attachment
from ..store import Store

# Time-to-live per section, as decided in ADR-0002.
TTL = {
    **dict.fromkeys(("messages", "substitutions", "overview"), timedelta(minutes=5)),
    **dict.fromkeys(
        ("grades", "attendance", "homework", "exams", "calendar", "announcements", "behavior"),
        timedelta(minutes=30),
    ),
    **dict.fromkeys(("timetable", "context", "files"), timedelta(hours=24)),
    "message": timedelta.max,  # a fetched body is immutable
}

type Cached[T] = tuple[list[T], datetime, bool]
# Section models and the names of every subject on the same page.
type WithSubjects[T] = tuple[Cached[T], list[str]]


def _now() -> datetime:
    return datetime.now(UTC)


def once[T](fetch: Callable[[], T]) -> Callable[[], T]:
    """Fetch at most once; a failure is raised again, not retried."""
    outcome: list[T | Exception] = []

    def call() -> T:
        if not outcome:
            try:
                outcome.append(fetch())
            except Exception as error:  # noqa: BLE001 - kept and raised again by the caller
                outcome.append(error)
        result = outcome[0]
        if isinstance(result, Exception):
            raise result
        return result

    return call


class ServiceCore:
    def __init__(
        self,
        session: Session,
        store: Store,
        clock: Callable[[], datetime] = _now,
        *,
        files_dir: Path = Path("data") / "files",
    ) -> None:
        self._session = session
        self._store = store
        self._clock = clock
        self._files = files_dir

    def page_url(self, path: str) -> str:
        """The address of a school page, for a person to open in a browser."""
        return self._session.base_url + path

    def save_unrecognized(self, name: str) -> Path | None:
        """Keep the last fetched page next to the files folder, for whoever fixes the parser.
        One file per tool, so the folder cannot grow."""
        page = getattr(self._session, "last_page", "")
        if not page:
            return None
        folder = self._files.parent / "unrecognized"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / f"{name}.html"
        path.touch(mode=0o600)
        path.write_text(page)
        return path

    def _cached[T: BaseModel](
        self,
        section: str,
        scope: str,
        ttl: timedelta,
        fetch: Callable[[], list[T]],
        model: type[T],
        key: Callable[[T], str],
        *,
        refresh: bool = False,
    ) -> Cached[T]:
        """Models, when they were fetched, and whether they are a stale fallback."""
        # A runtime generic: the section's model class picks the snapshot schema.
        adapter = TypeAdapter[list[T]](list[model])  # pyright: ignore[reportInvalidTypeForm]
        snapshot = self._store.load_snapshot(section, scope)
        now = self._clock()
        if snapshot and not refresh and now - snapshot[1] < ttl:
            return adapter.validate_json(snapshot[0]), snapshot[1], False
        try:
            models = fetch()
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            # A 4xx is an answer about the request, not an outage: never hide it behind a snapshot.
            if isinstance(error, httpx.HTTPStatusError) and error.response.is_client_error:
                raise MobiError(
                    f"The school rejected the {section} request ({scope or 'default'}, "
                    f"HTTP {error.response.status_code}). Change that argument; "
                    "get_context lists the valid values."
                ) from None
            if snapshot is None:
                raise MobiError(
                    "The school server cannot be reached and nothing is stored yet. "
                    "Try again later."
                ) from None
            return adapter.validate_json(snapshot[0]), snapshot[1], True
        self._store.save_snapshot(section, scope, adapter.dump_json(models).decode(), now)
        self._store.upsert_records(section, {key(m): m.model_dump_json() for m in models}, now)
        return models, now, False

    def today(self) -> date:
        """Today in the school's time zone."""
        return self._clock().astimezone(ZoneInfo("Europe/Warsaw")).date()

    @staticmethod
    def _next_page(href: str, base: str, page: int, section: str) -> tuple[dict[str, str], int]:
        link = urlsplit(href)
        query = parse_qsl(link.query, keep_blank_values=True)
        params = dict(query)
        number = params.get("strona", "")
        if (
            link.path.rstrip("/") != base.rstrip("/")
            or len(params) != len(query)
            or not set(params) <= {"uczen", "strona"}
            or not all(v.isascii() and v.isdigit() for v in params.values())
            or not number
            or int(number) <= page
        ):
            raise MobiError(
                f"The {section} page links to an unexpected address ({href}); "
                "the parser needs an update."
            )
        return params, int(number)

    def register_attachments(self, section: str, owner: str, files: list[Attachment]) -> None:
        """Store each file's metadata and link under `att:<section>:<owner>:<index>`."""
        self._store.upsert_records(
            "attachments",
            {f"att:{section}:{owner}:{n}": a.model_dump_json() for n, a in enumerate(files)},
            self._clock(),
        )
