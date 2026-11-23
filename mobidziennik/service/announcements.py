"""Announcements."""

from ..models import Announcement
from ..parsers.announcements import parse_announcements
from .core import TTL, Cached, ServiceCore


class AnnouncementsMixin(ServiceCore):
    def announcements(self, refresh: bool = False) -> Cached[Announcement]:
        """School announcements (komunikaty)."""
        return self._cached(
            "announcements",
            "",
            TTL["announcements"],
            lambda: parse_announcements(self._session.get("/dziennik/komunikaty", {})),
            Announcement,
            # The page has no ID: title and text together identify an announcement.
            lambda a: f"{a.title}|{a.body_text}",
            refresh=refresh,
        )
