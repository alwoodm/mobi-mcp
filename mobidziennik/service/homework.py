from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

from ..errors import UnknownId
from ..models import (
    Assignment,
    Attachment,
    SourceRef,
    Submission,
)
from ..parsers.homework import parse_homework_detail, parse_homework_list
from .core import TTL, Cached, ServiceCore, once

HOMEWORK_PATHS = {
    "current": "/dziennik/zadaniadomowe",
    "archive": "/dziennik/zadaniadomowearchiwalne",
}
HOMEWORK_DETAIL_PATH = "/dziennik/wyslijzadanie/"
# Query keys a stored detail link may carry; zmien_status_zrobienia would change the account.
HOMEWORK_DETAIL_KEYS = {"id_zadania", "uczen", "o", "strona"}


class HomeworkMixin(ServiceCore):
    MAX_HOMEWORK_PAGES = 10  # archive pages per call

    def homework(self, include_archived: bool, refresh: bool = False) -> Cached[Assignment]:
        """Current tasks (zadania domowe), plus the archive when asked; archive pages are capped."""

        def crawl() -> list[Assignment]:
            found: list[Assignment] = []
            for kind in ("current", "archive") if include_archived else ("current",):
                base = HOMEWORK_PATHS[kind]
                params: dict[str, str] = {}
                page = 1
                for _ in range(self.MAX_HOMEWORK_PAGES):
                    rows, href = parse_homework_list(self._session.get(base, params))
                    found += rows
                    if href is None:
                        break
                    params, page = self._next_page(href, base, page, "homework")
            return found

        return self._cached(
            "homework",
            f"archived={include_archived}",
            TTL["homework"],
            crawl,
            Assignment,
            lambda a: a.source_ref.source_key if a.source_ref else "",
            refresh=refresh,
        )

    def homework_href(self, id: str) -> str | None:
        """The address of a listed task's own page."""
        payload = self._store.record("homework", id)
        return Assignment.model_validate_json(payload).detail_href if payload else None

    def homework_detail(
        self, id: str, refresh: bool = False
    ) -> tuple[list[Assignment], list[Submission], datetime, bool]:
        """One task with its answers; the request parameters come from the listed row's link."""
        payload = self._store.record("homework", id)
        not_listed = UnknownId(
            f"No homework {id!r} is known. Use list_homework (with include_archived for "
            "old tasks) to find a valid ID."
        )
        if payload is None:
            raise not_listed
        link = urlsplit(Assignment.model_validate_json(payload).detail_href or "")
        query = parse_qsl(link.query, keep_blank_values=True)
        params = dict(query)
        if (
            link.path != HOMEWORK_DETAIL_PATH
            or len(params) != len(query)
            or not {"id_zadania", "uczen", "o"} <= set(params)
            or not set(params) <= HOMEWORK_DETAIL_KEYS
            or params["id_zadania"] != id
        ):
            raise not_listed

        def build() -> tuple[list[Assignment], list[Submission]]:
            task, answers = parse_homework_detail(self._session.get(link.path, params))
            files = [*(task.attachments or []), *(f for a in answers for f in a.attachments or [])]
            self.register_attachments("homework", id, files)
            refs = iter(range(len(files)))

            def with_ids(items: list[Attachment]) -> list[Attachment]:
                return [
                    f.model_copy(
                        update={
                            "source_ref": SourceRef(
                                origin="mobidziennik",
                                namespace="attachment_id",
                                scope_key="homework",
                                source_key=f"att:homework:{id}:{next(refs)}",
                            )
                        }
                    )
                    for f in items
                ]

            task.attachments = with_ids(task.attachments or [])
            ref = SourceRef(
                origin="mobidziennik", namespace="homework", scope_key="detail", source_key=id
            )
            for n, answer in enumerate(answers):
                answer.assignment = ref
                answer.attachments = with_ids(answer.attachments or [])
                answer.source_ref = ref.model_copy(update={"source_key": f"{id}|{n}"})
            return [task], answers

        built = once(build)
        scope = f"id={id}"
        tasks, fetched, stale = self._cached(
            "homework_detail",
            scope,
            TTL["homework"],
            lambda: built()[0],
            Assignment,
            lambda _: id,
            refresh=refresh,
        )
        answers, fetched2, stale2 = self._cached(
            "homework_answers",
            scope,
            TTL["homework"],
            lambda: built()[1],
            Submission,
            lambda a: a.source_ref.source_key if a.source_ref else id,
            refresh=refresh,
        )
        return tasks, answers, min(fetched, fetched2), stale or stale2
