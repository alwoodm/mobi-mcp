"""The student, school and current term."""

from collections.abc import Callable
from contextlib import suppress

from ..errors import MobiError
from ..models.school import ContextInfo
from ..parsers.account import parse_account, parse_grade_term
from .core import TTL, Cached, ServiceCore


class ContextMixin(ServiceCore):
    def context(self, refresh: bool = False) -> Cached[ContextInfo]:
        """Student, school and current term. A page with an unknown layout leaves its part None."""

        def fetch() -> list[ContextInfo]:
            info = ContextInfo()
            parsers: tuple[tuple[str, Callable[[str], ContextInfo]], ...] = (
                ("/mobile/glowna", parse_account),
                ("/mobile/oceny", lambda html: ContextInfo(term=parse_grade_term(html))),
            )
            for path, parse in parsers:
                # A page with an unknown layout only leaves its part out.
                with suppress(MobiError):
                    page = parse(self._session.get(path))
                    info = info.model_copy(update=page.model_dump(exclude_none=True))
            if info == ContextInfo():
                raise MobiError("Neither the start page nor the grades page could be read.")
            return [info]

        return self._cached(
            "context",
            "all",
            TTL["context"],
            fetch,
            ContextInfo,
            lambda _: "context",
            refresh=refresh,
        )
