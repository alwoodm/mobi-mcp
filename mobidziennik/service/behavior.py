"""Behavior notes."""

from ..models import BehaviorEntry
from ..parsers.behavior import parse_behavior
from .core import TTL, Cached, ServiceCore


class BehaviorMixin(ServiceCore):
    def behavior(self, refresh: bool = False) -> Cached[BehaviorEntry]:
        """Behavior notes (zachowanie)."""
        return self._cached(
            "behavior",
            "",
            TTL["behavior"],
            lambda: parse_behavior(self._session.get("/dziennik/zachowanie", {})),
            BehaviorEntry,
            # The page has no ID: time, kind and text identify a note.
            lambda b: f"{b.entered_at}|{b.kind_raw}|{b.body_text}",
            refresh=refresh,
        )
