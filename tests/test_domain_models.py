import unittest
from datetime import date

from pydantic import ValidationError

from mobidziennik.models import (
    AllDayPeriod,
    AttendanceSummary,
    CalendarEvent,
    Collection,
    CollectionMetadata,
    CollectionScope,
    Message,
    Money,
    SourceRef,
    TimedPeriod,
)


class DomainTests(unittest.TestCase):
    def test_all_day_roundtrip_preserves_dates(self):
        event = CalendarEvent(
            title="Test", period=AllDayPeriod(start=date(2026, 11, 16), end=date(2026, 11, 16))
        )
        restored = CalendarEvent.model_validate_json(event.model_dump_json())
        self.assertIs(type(restored.period.start), date)
        self.assertEqual(restored, event)

    def test_period_validation(self):
        with self.assertRaises(ValidationError):
            AllDayPeriod(start="2026-11-17", end="2026-11-16")
        with self.assertRaises(ValidationError):
            TimedPeriod(start="2026-11-16T10:00:00")
        with self.assertRaises(ValidationError):
            TimedPeriod(start="2026-11-16T10:00:00+01:00", end="2026-11-16T08:00:00+01:00")

    def test_scoped_identity(self):
        first = SourceRef(
            origin="https://school.example",
            namespace="inbox",
            scope_key="account/year",
            source_key="1",
        )
        second = first.model_copy(update={"namespace": "sent"})
        self.assertNotEqual(first, second)
        with self.assertRaises(ValidationError):
            SourceRef(origin="school", namespace="inbox", scope_key="", source_key="1")

    def test_unknown_list_is_distinct_from_empty(self):
        self.assertIsNone(Message(subject="Test").attachments)
        self.assertEqual(Message(subject="Test", attachments=[]).attachments, [])
        with self.assertRaises(ValidationError):
            Message(subject="Test", is_read=True)

    def test_generic_collection_validates_items(self):
        metadata = CollectionMetadata(
            scope=CollectionScope(module="messages"),
            observed_at="2026-11-16T10:00:00Z",
            source="cache",
        )
        data = Collection[Message](metadata=metadata, items=[{"subject": "Test"}])
        self.assertIsInstance(data.items[0], Message)
        self.assertEqual(data.metadata.completeness, "unknown")
        with self.assertRaises(ValidationError):
            Collection[Message](metadata=metadata, items=[{"amount": 1}])

    def test_percentage_and_money(self):
        with self.assertRaises(ValidationError):
            AttendanceSummary(scope=CollectionScope(module="attendance"), reported_percentage=101)
        with self.assertRaises(ValidationError):
            Money(amount="NaN", currency="PLN")
        self.assertEqual(
            Money(amount="12.34", currency="PLN").model_dump(mode="json")["amount"], "12.34"
        )
