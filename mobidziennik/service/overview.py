"""State the overview tool reads: the cut-off time and new grades."""

from datetime import datetime, timedelta

from ..models import Grade
from .core import ServiceCore


class OverviewMixin(ServiceCore):
    def overview_since(self, given: datetime | None) -> tuple[datetime, bool]:
        """The cut-off time and whether it is the first run (then first-seen dates mean nothing)."""
        last = self._store.get_meta("overview_last")
        if last is None:
            week_ago = self._clock() - timedelta(days=7)
            return max(given, week_ago) if given else week_ago, True
        return given or datetime.fromisoformat(last), False

    def overview_done(self) -> None:
        self._store.set_meta("overview_last", self._clock().isoformat())

    def grades_first_seen_since(self, since: datetime) -> list[Grade]:
        """Grades the store saw for the first time after `since`, newest first."""
        found = self._store.records_first_seen_since("grades", since)
        return [Grade.model_validate_json(p) for p in reversed(found)]
