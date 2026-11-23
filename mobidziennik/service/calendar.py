"""Calendar."""

from ..errors import MobiError
from ..models import CalendarEvent
from ..parsers.calendar import parse_calendar, parse_calendar_array, parse_calendar_event
from .core import TTL, Cached, ServiceCore

CALENDAR_PATH = "/dziennik/kalendarz"
CALENDAR_WIDGET_PATH = "/dziennik/kalendarzklasowy"
CALENDAR_DETAIL_PATH = "/dziennik/ajaxkalendarzklasowy"


class CalendarMixin(ServiceCore):
    def calendar(self, refresh: bool = False) -> Cached[CalendarEvent]:
        """Class calendar events (kalendarz) as the list page gives them."""
        return self._cached(
            "calendar",
            "",
            TTL["calendar"],
            self._fetch_calendar,
            CalendarEvent,
            # Synthetic entries (holidays) have no ID: start and title identify them.
            lambda e: e.source_ref.source_key if e.source_ref else f"{e.period.start}|{e.title}",
            refresh=refresh,
        )

    def _fetch_calendar(self) -> list[CalendarEvent]:
        events = parse_calendar(self._session.get(CALENDAR_PATH))
        # Only the widget page carries the array with the detail form fields (typ, uczen).
        widget = parse_calendar_array(self._session.get(CALENDAR_WIDGET_PATH)) or []
        forms = {e.source_ref.source_key: e.detail_form for e in widget if e.source_ref}
        return [
            e.model_copy(update={"detail_form": forms.get(e.source_ref.source_key)})
            if e.source_ref and e.source_ref.source_key in forms
            else e
            for e in events
        ]

    def calendar_event(self, id: str, refresh: bool = False) -> Cached[CalendarEvent]:
        """One event with its detail text; a form POST, because a GET returns an empty body."""
        payload = self._store.record("calendar", id)
        if payload is None:
            raise MobiError(
                f"No calendar event {id!r} is known. Use list_calendar to find a valid ID."
            )
        listed = CalendarEvent.model_validate_json(payload)
        if listed.detail_form is None:
            raise MobiError(
                f"Calendar event {id!r} has no detail record at the school; "
                "list_calendar already shows everything there is."
            )
        form = listed.detail_form

        def fetch() -> list[CalendarEvent]:
            title, body = parse_calendar_event(self._session.post_form(CALENDAR_DETAIL_PATH, form))
            return [listed.model_copy(update={"title": title, "description": body})]

        return self._cached(
            "calendar_event",
            f"id={id}",
            TTL["calendar"],
            fetch,
            CalendarEvent,
            lambda _: id,
            refresh=refresh,
        )
