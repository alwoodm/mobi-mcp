"""Normalize explicit source values; retain original strings in Grade.details."""

import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from .errors import MobiError

MONTHS = {
    name: number
    for number, name in enumerate(
        [
            "stycznia",
            "lutego",
            "marca",
            "kwietnia",
            "maja",
            "czerwca",
            "lipca",
            "sierpnia",
            "września",
            "października",
            "listopada",
            "grudnia",
        ],
        1,
    )
}


def polish_date(value: str) -> date:
    match = re.search(r"(\d{1,2}) (\w+) (\d{4})", value)
    if not match or match[2] not in MONTHS:
        raise MobiError("A grade has no recognisable date; the parser needs an update.")
    try:
        return date(int(match[3]), MONTHS[match[2]], int(match[1]))
    except ValueError:
        raise MobiError("A grade has an invalid date; the parser needs an update.") from None


def normalize_details(details: list[str]) -> dict[str, Any]:
    fields: dict[str, str] = {}
    for detail in details:
        key, separator, value = detail.partition(":")
        if separator:
            fields[key.strip()] = value.strip()
    result: dict[str, Any] = {
        "teacher": fields.get("Wpisał(a)"),
        "comment": fields.get("Komentarz"),
        "weight_label": fields.get("Waga"),
    }
    if "Wartość oceny" in fields:
        result["numeric_value"] = fields["Wartość oceny"].replace(",", ".")
    if "Waga" in fields:
        match = re.fullmatch(r"(?:.*\()?([0-9]+(?:[.,][0-9]+)?)\)?", fields["Waga"])
        if not match:
            raise MobiError("A grade has an unrecognised weight; the parser needs an update.")
        result["weight"] = match[1].replace(",", ".")
    if "Liczona do średniej" in fields:
        value = fields["Liczona do średniej"].lower()
        if value not in ("tak", "nie"):
            raise MobiError("A grade has an unrecognised average flag; the parser needs an update.")
        result["counts_toward_average"] = value == "tak"
    if "Wpisano na lekcji" in fields:
        result["lesson_date"] = polish_date(fields["Wpisano na lekcji"])
    if "Wpisano" in fields:
        day = polish_date(fields["Wpisano"])
        match = re.search(r"godzina (\d{2}):(\d{2}):(\d{2})", fields["Wpisano"])
        if not match:
            raise MobiError("A grade has an unrecognised entry time; the parser needs an update.")
        try:
            result["entered_at"] = datetime(
                day.year,
                day.month,
                day.day,
                *map(int, match.groups()),
                tzinfo=ZoneInfo("Europe/Warsaw"),
            )
        except ValueError:
            raise MobiError(
                "A grade has an invalid entry time; the parser needs an update."
            ) from None
    return result


_DATE = re.compile(r"(\d{1,2}) (\w+) (\d{4})")
# Exam and message lists write "26 lis": the first three letters of the genitive.
# shortcut: only lis, paź, wrz and gru were seen live; check others when a page shows them.
ANY_MONTHS = MONTHS | {name[:3]: number for name, number in MONTHS.items()}
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_ZONE = ZoneInfo("Europe/Warsaw")


def moment(value: str, error: str) -> datetime | None:
    """The first date in `value` with the first clock time after it, in the school's zone."""
    found = _DATE.search(value)
    month = ANY_MONTHS.get(found[2]) if found else None
    if not found or month is None:
        return None
    clock = _CLOCK.search(value, found.end())
    if clock is None:
        return None
    try:
        day = date(int(found[3]), month, int(found[1]))
        hour, minute, second = int(clock[1]), int(clock[2]), int(clock[3] or 0)
        return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=_ZONE)
    except ValueError:
        raise MobiError(error) from None
