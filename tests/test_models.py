import unittest
from decimal import Decimal

from pydantic import ValidationError

from mobidziennik.models import Grade
from mobidziennik.normalization import normalize_details


class ModelTests(unittest.TestCase):
    def grade(self, **fields):
        return Grade(
            source_id="1",
            subject="Test",
            display_value="np",
            context="I okres",
            is_struck_through=False,
            **fields,
        )

    def test_zero_and_false_are_not_missing(self):
        grade = self.grade(
            **normalize_details(["Wartość oceny: 0", "Waga: (0)", "Liczona do średniej: nie"])
        )
        self.assertEqual(grade.numeric_value, Decimal("0"))
        self.assertEqual(grade.weight, Decimal("0"))
        self.assertIs(grade.counts_toward_average, False)
        self.assertIsNone(self.grade().numeric_value)

    def test_decimal_and_timezone(self):
        grade = self.grade(
            **normalize_details(
                [
                    "Wartość oceny: 2.75",
                    "Waga: Bardzo ważna (4)",
                    "Wpisano: sobota, 24 października 2026, godzina 22:06:38",
                    "Wpisano na lekcji: 5 października 2026, 09:50 - 10:35",
                ]
            )
        )
        self.assertEqual(grade.numeric_value, Decimal("2.75"))
        self.assertEqual(grade.weight, Decimal("4"))
        self.assertEqual(grade.entered_at.utcoffset().total_seconds(), 7200)
        self.assertEqual(str(grade.lesson_date), "2026-10-05")
        self.assertEqual(Grade.model_validate_json(grade.model_dump_json()), grade)

    def test_invalid_values_rejected(self):
        for fields in ({"weight": -1}, {"numeric_value": "NaN"}, {"unknown": 1}):
            with self.assertRaises(ValidationError):
                self.grade(**fields)
