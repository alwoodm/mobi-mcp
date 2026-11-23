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
