"""Write sanitized HTML fixtures from saved pages (private-export/pages/*.json).

Not part of the package. Usage: uv run python tools/sanitize_fixtures.py

Text is replaced unless it is on the keep list (UI labels, subject names, dates,
numbers, grade marks). Replacements are deterministic and consistent: the same
original always gets the same placeholder (Osoba7, Tekst12, plik3.pdf) and the
same numeric ID always maps to the same new ID. A leak check runs before anything
is written and never prints the leaked value.
"""

import argparse
import json
import re
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote_plus, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag
from bs4.element import Comment, Doctype, NavigableString, Script, Stylesheet

ROOT = Path(__file__).resolve().parents[1]

# (section, fixture name, saved page, what it shows)
SELECTION: list[tuple[str, str, str, str]] = [
    (
        "grades",
        "mobile-oceny",
        "extra-nested_9",
        "/mobile/oceny: partial grades with detail templates",
    ),
    (
        "grades",
        "mobile-oceny-koncowe",
        "extra-nested_10",
        "/mobile/oceny/?koncowe=true: final grades",
    ),
    ("grades", "dziennik-oceny", "desktop-view_2", "/dziennik/oceny: desktop grade table"),
    (
        "grades",
        "dziennik-oceny-semestr-2",
        "extra-nested_0",
        "/dziennik/oceny/?semestr=2: second term",
    ),
    ("attendance", "statystyka", "desktop-view_8", "/dziennik/statystykafrekwencji: summary table"),
    (
        "attendance",
        "tydzien-2026-09-14",
        "attendance-get-week_2",
        "/dziennik/frekwencja: full week",
    ),
    (
        "attendance",
        "tydzien-2026-11-09",
        "attendance-get-week_10",
        "week with a holiday, partly future",
    ),
    ("attendance", "tydzien-2026-11-23", "attendance-get-week_12", "future week, no records yet"),
    ("timetable", "podstawowy-2026-09-14", "timetable-week_2", "/dziennik/planlekcji: full week"),
    ("timetable", "podstawowy-2026-11-09", "timetable-week_10", "week with a free day (11 Nov)"),
    ("timetable", "podstawowy-2027-01-18", "timetable-week_20", "winter break: empty week"),
    ("timetable", "pozalekcyjny-2026-11-09", "other-timetables-schedule_10", "typ=pozalekcyjny"),
    ("substitutions", "zastepstwa", "desktop-view_16", "/dziennik/zastepstwa (no substitutions)"),
    (
        "substitutions",
        "mobile-zastepstwa",
        "extra-nested_22",
        "/mobile/zastepstwa (no substitutions)",
    ),
    ("messages", "odebrane-strona-1", "messages-list_0", "/dziennik/wiadomosci: inbox page 1 of 4"),
    ("messages", "odebrane-strona-2", "message-pages-inbox_page_0", "inbox page 2 (odebrane=2)"),
    ("messages", "odebrane-strona-4", "message-pages-inbox_page_2", "inbox last page, 5 rows"),
    ("messages", "wyslane", "messages-list_1", "/dziennik/wiadomosciwyslane: sent list"),
    (
        "messages",
        "odebrana-4-zalaczniki",
        "message-detail-message_52",
        "received body, 4 attachments",
    ),
    ("messages", "odebrana", "message-detail-message_0", "received body, no attachment"),
    ("messages", "wyslana-zalacznik", "message-detail-message_22", "sent body, 1 attachment"),
    ("messages", "wyslana", "message-detail-message_23", "sent body, no attachment"),
    ("homework", "zadaniadomowe", "desktop-view_9", "/dziennik/zadaniadomowe: current list"),
    ("homework", "zadaniadomowearchiwalne", "desktop-view_10", "archive list with pagination"),
    ("homework", "zadanie-zalacznik", "editor-0", "/dziennik/wyslijzadanie/: task with attachment"),
    ("homework", "zadanie", "editor-2", "task detail without attachment"),
    ("exams", "sprawdziany", "desktop-view_11", "/dziennik/sprawdziany: upcoming"),
    ("exams", "archiwum-strona-1", "desktop-view_12", "/dziennik/sprawdzianyarchiwalne: page 1"),
    ("exams", "archiwum-strona-2", "extra-nested_2", "archive page 2 (strona=2)"),
    ("exams", "archiwum-strona-3", "extra-nested_3", "archive last page (strona=3)"),
    ("calendar", "kalendarzklasowy", "desktop-view_17", "/dziennik/kalendarzklasowy (DOM only)"),
    ("calendar", "kalendarz", "desktop-view_18", "/dziennik/kalendarz (DOM only)"),
    (
        "calendar",
        "szczegol-kalendarz",
        "calendar-detail-0",
        "ajaxkalendarzklasowy POST, typ=kalendarz",
    ),
    ("calendar", "szczegol-sprawdzian", "calendar-detail-17", "detail POST, typ=sprawdzian"),
    ("calendar", "szczegol-wycieczka", "calendar-detail-47", "detail POST, typ=wycieczka"),
    ("calendar", "szczegol-dzien-wolny", "calendar-detail-48", "detail POST, typ=dzien_wolny"),
    ("announcements", "komunikaty", "messages-list_3", "/dziennik/komunikaty"),
    ("announcements", "mobile-komunikaty", "mobile-side-mobile_side_4", "/mobile/komunikaty"),
    ("behavior", "zachowanie", "desktop-view_5", "/dziennik/zachowanie"),
    ("behavior", "mobile-zachowanie", "extra-nested_11", "/mobile/zachowanie with templates"),
    ("files", "bazaplikow", "desktop-view_19", "/dziennik/bazaplikow: 5 files"),
    ("files", "mobile-bazaplikow", "extra-nested_18", "/mobile/bazaplikow"),
    ("context", "mobile-glowna", "mobile-side-mobile_side_0", "/mobile/glowna: start page"),
    # Raw server HTML from the first live run; several pages above are browser-saved DOMs.
    ("timetable", "live-planlekcji", "live-planlekcji", "raw /dziennik/planlekcji: title boxes"),
    ("substitutions", "live-zastepstwa", "live-zastepstwa", "raw /dziennik/zastepstwa: rows"),
    ("exams", "live-sprawdziany", "live-sprawdziany", "raw /dziennik/sprawdziany: short dates"),
    (
        "exams",
        "live-sprawdzianyarchiwalne",
        "live-sprawdzianyarchiwalne",
        "raw /dziennik/sprawdzianyarchiwalne",
    ),
    (
        "attendance",
        "live-statystyka",
        "live-statystykafrekwencji",
        "raw /dziennik/statystykafrekwencji: per-term columns",
    ),
    ("grades", "live-mobile-oceny-koncowe", "live-oceny-koncowe", "raw /mobile/oceny?koncowe=true"),
]
SUBJECTS_FROM = "extra-nested_9"  # /mobile/oceny: subject names come from tr.subject cells

# UI vocabulary kept verbatim (case-insensitive, whole words). Everything else is replaced.
VOCABULARY = """
Ocena|Oceny|Ocena anulowana|Opis oceny|Wpisał(a)|Wpisał|Wpisała|Komentarz|Waga|Wartość oceny
Liczona do średniej|Wpisano na lekcji|Wpisano|godzina|godz.|tak|nie|okres|Średnia|średnia ważona
śródroczna|roczna|końcowa|przewidywana|proponowana|cząstkowe|klasyfikacyjne|Przedmiot|Przedmioty
Sprawdzian|Kartkówka|Odpowiedź ustna|Praca domowa|Praca klasowa|Aktywność|Projekt|Test|Zadanie
Inne|Kategoria|Semestr|Rok szkolny|Brak ocen|np|nb|bz|zw|nk|ns
Frekwencja|Frekwencja w %|Obecność|Obecny|Nieobecność|Nieobecności|usprawiedliwiona
nieusprawiedliwiona|Spóźnienie|Zwolnienie|Zwolniony|Podsumowanie|Cały rok|Zestawienie|Legenda
Liczba|godzin|lekcji|Lekcja|Lekcje|Razem|Suma|Procent|Usprawiedliwienie|Obecności|Tydzień
Uczeń|Statystyka frekwencji
poniedziałek|wtorek|środa|czwartek|piątek|sobota|niedziela|Pn|Wt|Śr|Cz|Pt|Sb|Nd
styczeń|luty|marzec|kwiecień|maj|czerwiec|lipiec|sierpień|wrzesień|październik|listopad|grudzień
stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|września|października|listopada|grudnia
Plan lekcji|Plan zajęć|Plan|sala|gr.|grupa|Zastępstwa|Zastępstwo|odwołana|odwołane|Brak zastępstw
Nr|Godzina|Godziny|Dzień wolny|Wolne|Święto|podstawowy|pozalekcyjny|świetlicowy|Zajęcia|Przerwa
Wiadomości|Wiadomość|Odebrane|Wysłane|Temat|Nadawca|Odbiorca|Odbiorcy|Data|Data wysłania
Data odczytania|Otrzymano|Wysłano|Przeczytana|Nieprzeczytana|Przeczytano|Załączniki|Załącznik
Treść|Od|Do|Strona|Następna|Poprzednia|Foldery|Kosz|Brak wiadomości
Zadania domowe|Zadanie domowe|Zadania|Termin|Termin oddania|Termin wykonania|Data dodania|Opis
Status|Archiwum|Archiwalne|Odpowiedź|Odpowiedzi|Wykonane|Niewykonane|Do wykonania|Nauczyciel
Brak zadań|Sprawdziany|Kartkówki|Rodzaj|Zakres|Typ|Brak sprawdzianów
Kalendarz|Kalendarz klasowy|Wydarzenie|Wydarzenia|Wycieczka|Zebranie|Wywiadówka|Dzisiaj|Dziś
Miesiąc|Początek|Koniec|Szczegóły|Dzień
Zachowanie|Uwagi|Uwaga|Pochwała|Pochwały|pozytywna|negatywna|neutralna|Punkty|pkt
Brak uwag|Baza plików|Nazwa|Rozmiar|Plik|Pliki|Pobierz|KB|MB|Komunikaty|Komunikat
Brak komunikatów|Klasa|Wychowawca|Rodzic|Strona główna|Wyloguj|Menu|Szukaj|Pokaż|Ukryj|Zamknij
Powrót|Wróć|Drukuj|Wszystkie|Brak danych|Brak|Dziennik|mobiDziennik|Mapa strony|Pomoc
Ustawienia|Wybierz|Lp.|Lp|więcej|school|school.example|pl|Poprzedni|Odpowiedz|Praca|Statystyka
Archiwizuj|Skasuj|Oznacz|Zaznacz|Zrobione|Zmian|Wyszukiwarka|Wykresy|Program|Instrukcje|Ankiety
Biblioteka|Powiadomienia|Uczniowie|Logo|Icon|Copyright
zastępstw|uwag|ocen|wpisów|wydarzeń|plików|zadań|wiadomości|sprawdzianów|komunikatów|danych
"""

WHOLE_NODE = 8  # a text with this many unknown words is replaced as one block
LETTERS = r"[^\W\d_]"
WORD = re.compile(rf"{LETTERS}+(?:['’-]{LETTERS}+)*")
EMAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
URL = r"https?://[^\s<>\"']+"
# A bare 9-digit run is a phone only after +48 or "tel"; otherwise it is an ID.
AFTER_TEL = r"(?i:(?<=tel)|(?<=tel )|(?<=tel\.)|(?<=tel\. )|(?<=tel:)|(?<=tel: ))"
LANDLINE = r"(?:\(\d{2}\)\s*|\d{2}[ -])\d{3}[ -]\d{2}[ -]\d{2}"  # (22) 123 45 67, 22 123-45-67
PHONE = (
    rf"(?<!\d)(?:\+48[ -]?\d{{9}}|{AFTER_TEL}\d{{9}}"
    rf"|(?:\+48[ -]?)?(?:\d{{3}}[ -]\d{{3}}[ -]\d{{3}}|{LANDLINE}))(?!\d)"
)
NUMBER = r"\d+(?:[.,:/-]\d+)*"
LIGHT = set(" \t\r\n\xa0.,'’-–")
# Identifiers are kept unless they contain a capitalized word (a possible name).
IDENT = re.compile(r"(?!.*(?<![A-Za-z])[A-Z][a-z]{2})[A-Za-z0-9_\-.:\[\]#]*")
LOWER_IDENT = re.compile(r"[a-z0-9_\-.:/]*")
RANDOM_TOKEN = re.compile(r"(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9+/=_\-]{20,}")
SECRET_ATTR = re.compile(r"token|csrf|nonce|hash|secret|session|signature", re.I)
URL_ATTRS = {
    "href",
    "src",
    "action",
    "link",
    "data-url",
    "data-baseurl",
    "data-systemurl",
    "data-redirect",
    "data-href",
    "formaction",
    "background",
    "poster",
    "cite",
}
TEXT_ATTRS = {
    "title",
    "original-title",
    "data-original-title",
    "alt",
    "label",
    "placeholder",
    "aria-label",
    "data-content",
    "data-title",
    "data-column-btn-text",
    "summary",
}
TEXT_INPUTS = {"text", "email", "tel", "search", "url", ""}
# Vendor hosts present in the page chrome of every saved page; other hosts are replaced.
VENDOR_HOSTS = {"www.mobidziennik.pl", "www.oswiata.wizja.net", "www.w3.org"}
ASSET = re.compile(r"[a-z0-9_\-]+\.(?:css|js|ico|png|gif|svg|jpg|woff2?|ttf)")
FILE = re.compile(r"(.+)\.([A-Za-z0-9]{1,5})")
# Where a pure number of any length is an ID (person, message, row). Layout and paging stay.
ID_ATTRS = {"uid", "uczen", "rel", "id", "data-id"}
ID_FIELDS = {"uczen", "uczniowie[]"}  # select/input names whose values are student IDs
CAMEL = re.compile(r"(?<=[^\W\d_])(?=[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż])")


class LeakError(Exception):
    """A real value from the inputs survived sanitizing."""


def is_year_or_date(digits: str) -> bool:
    if len(digits) == 4:
        return 1900 <= int(digits) <= 2099
    if len(digits) == 8 and digits.startswith("20"):
        try:
            date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
        except ValueError:
            return False
        return True
    return False


def parse(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser", multi_valued_attributes=None)


def attr(tag: Tag, name: str) -> str:
    value = tag.get(name)
    return value if isinstance(value, str) else ""


def content(soup: BeautifulSoup, classes: bool = False) -> str:
    """Every string and attribute value a reader can see, except CSS (and classes)."""
    strings = soup.find_all(string=True)
    parts = [str(s) for s in strings if not isinstance(s, Comment | Stylesheet)]
    for tag in soup.find_all(True):
        parts += [str(v) for k, v in tag.attrs.items() if classes or k != "class"]
    return "\n".join(parts)


def is_id_param(key: str) -> bool:
    return key in ("id", "uczen") or key.startswith("id_")


def is_id_attr(tag: Tag, name: str) -> bool:
    if name in ID_ATTRS:
        return True
    owner = tag.find_parent("select") if tag.name == "option" else tag
    return name == "value" and owner is not None and attr(owner, "name") in ID_FIELDS


def ids(soup: BeautifulSoup) -> set[str]:
    """Pure-number values in ID positions: ID attributes and ID query parameters."""
    found: set[str] = set()
    for tag in soup.find_all(True):
        for name, value in tag.attrs.items():
            value = str(value)
            if value.isdigit() and is_id_attr(tag, name):
                found.add(value)
            query = urlsplit(value).query if "?" in value else ""
            found |= {v for k, v in parse_qsl(query) if v.isdigit() and is_id_param(k)}
    return found


def letter_runs(text: str) -> set[str]:
    """Lowercased letter runs, plus the pieces of joined forms like 'JKowalski'."""
    runs = re.findall(rf"{LETTERS}+", text)
    return {p.lower() for run in runs for p in [run, *CAMEL.sub(" ", run).split()]}


def subjects(html: str) -> list[str]:
    cells = (row.find("td") for row in parse(html).select("tr.subject"))
    return sorted({c.get_text(" ", strip=True) for c in cells if isinstance(c, Tag)})


class Sanitizer:
    def __init__(self, host: str, pages: Sequence[str], keep: Iterable[str] = ()) -> None:
        self.host = host.lower()
        self.token = self.host.split(".")[0]
        words = [w.strip() for w in re.split(r"[|\n]", VOCABULARY) if w.strip()]
        self.keep = sorted({*words, *keep}, key=len, reverse=True)
        keep_re = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in self.keep)
        self.keep_words = {w.lower() for k in self.keep for w in WORD.findall(k)}
        self.keep_re = re.compile(rf"(?i:(?<!{LETTERS})(?:{keep_re})(?!{LETTERS}))")
        self.tokens = re.compile(
            rf"(?P<email>{EMAIL})|(?P<url>{URL})|(?P<phone>{PHONE})|(?P<keep>{self.keep_re.pattern})"
            rf"|(?P<num>{NUMBER})|(?P<word>{WORD.pattern})|(?P<other>.)",
            re.S,
        )
        self.subjects = set(keep)
        self.reserved: set[str] = set()
        for html in pages:
            soup = parse(html)
            self.reserved |= ids(soup)
            self.reserved |= {
                d for d in re.findall(r"\d{4,}", content(soup)) if not is_year_or_date(d)
            }
        self.ids: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.texts: dict[str, str] = {}
        self.values: dict[str, str] = {}
        self.emails: dict[str, str] = {}
        self.secret_names: set[str] = set()  # lowercased; checked in any letter case
        self.secret_texts: set[str] = set()

    # Placeholders -----------------------------------------------------------

    def _id(self, digits: str) -> str:
        if digits not in self.ids:
            candidate = 10001 + len(self.ids)
            while str(candidate) in self.reserved or str(candidate) in self.ids.values():
                candidate += 1
            self.ids[digits] = str(candidate)
        return self.ids[digits]

    def map_digits(self, value: str) -> str:
        return re.sub(r"\d{4,}", lambda m: m[0] if is_year_or_date(m[0]) else self._id(m[0]), value)

    def _placeholder(self, table: dict[str, str], key: str, make: str) -> str:
        if key not in table:
            table[key] = make.format(len(table) + 1)
        return table[key]

    def _name(self, word: str) -> str:
        if len(word) >= 3 and word.lower() not in self.keep_words:  # "Polski" of "język polski"
            self.secret_names.add(word.lower())
        return self._placeholder(self.names, word, "Osoba{}")

    def _text(self, text: str) -> str:
        key = " ".join(text.split())
        if len(key) >= 12 and " " in key:  # single lowercase words collide with app identifiers
            self.secret_texts.add(key)
        return self._placeholder(self.texts, key, "Tekst{}")

    def _value(self, value: str) -> str:
        if len(value) >= 4:
            self.secret_texts.add(value)
        match = FILE.fullmatch(value)
        if match:
            return self._placeholder(self.values, value, "plik{}." + match[2].lower())
        return self._placeholder(self.values, value, "wartosc{}")

    def _email(self, email: str) -> str:
        self.secret_texts.add(email)
        return self._placeholder(self.emails, email.lower(), "osoba{}@example.invalid")

    def _hosts(self, value: str) -> str:
        value = re.sub(re.escape(self.host), "school.example", value, flags=re.I)
        return re.sub(re.escape(self.token), "school", value, flags=re.I)

    # Text -------------------------------------------------------------------

    def _safe_word(self, word: str) -> bool:
        return len(word) == 1 or re.fullmatch(r"[IVX]+", word) is not None  # Roman numerals

    def _span(self, span: str) -> str:
        key = " ".join(span.split()).lower()
        if len(key) >= 4 and span.islower() and any(w.lower().startswith(key) for w in self.keep):
            return span  # a shortened subject name, e.g. in the timetable
        words = WORD.findall(span)
        if len(words) <= 4 and all(w[0].isupper() for w in words):
            return WORD.sub(lambda m: self._name(m[0]), span)
        return self._text(span)

    def _names_in_vocabulary(self, tokens: list[tuple[str, str]]) -> None:
        """A capitalized kept word next to a name is part of it ("Anna Sobota", "Maj Jan")."""

        def is_name(i: int) -> bool:
            kind, token = tokens[i]
            return kind == "word" and not self._safe_word(token) and token[0].isupper()

        for i, (kind, token) in enumerate(tokens):
            if kind != "keep" or not token[0].isupper() or token in self.subjects:
                continue
            if not WORD.fullmatch(token):
                continue
            before, after = i - 1, i + 1
            while before >= 0 and tokens[before][1].isspace():
                before -= 1
            while after < len(tokens) and tokens[after][1].isspace():
                after += 1
            if (before >= 0 and is_name(before)) or (after < len(tokens) and is_name(after)):
                tokens[i] = ("word", token)

    def clean_text(self, value: str) -> str:
        core = value.strip()
        if not core:
            return value
        lead, trail = value[: len(value) - len(value.lstrip())], value[len(value.rstrip()) :]
        tokens = [(m.lastgroup or "other", m[0]) for m in self.tokens.finditer(self._hosts(core))]
        self._names_in_vocabulary(tokens)
        unknown = sum(kind == "word" and not self._safe_word(t) for kind, t in tokens)
        if unknown >= WHOLE_NODE:
            return lead + self._text(core) + trail
        out: list[str] = []
        span: list[str] = []
        gap: list[str] = []

        def close() -> None:
            if span:
                out.append(self._span("".join(span)))
                span.clear()
            out.extend(gap)
            gap.clear()

        for kind, token in tokens:
            if kind == "word" and not self._safe_word(token):
                span.extend(gap)
                gap.clear()
                span.append(token)
            elif span and (token in LIGHT or (kind == "word" and token.islower())):
                gap.append(token)
            else:
                close()
                if kind == "email":
                    token = self._email(token)
                elif kind == "url":
                    token = self.clean_url(token)
                elif kind == "phone":
                    self.secret_texts.add(token)
                    token = "000 000 000"
                elif kind == "num":
                    token = self.map_digits(token)
                out.append(token)
        close()
        return lead + "".join(out) + trail

    # URLs and attributes ----------------------------------------------------

    def _segment(self, raw: str) -> str:
        value = unquote_plus(raw)
        if not value or ASSET.fullmatch(value) or re.fullmatch(r"[a-z0-9_\-]+", value):
            return self.map_digits(raw)
        return quote(self._value(value))

    def _query_value(self, raw: str) -> str:
        value = unquote_plus(raw)
        if re.fullmatch(r"[a-z0-9_\-.:,/]*", value):
            return self.map_digits(raw)
        return quote(self._value(value))

    def clean_url(self, url: str) -> str:
        lower = url.lower()
        if lower.startswith("javascript:"):
            return "javascript:void(0)"
        if lower.startswith("mailto:"):
            return "mailto:" + self._email(url[7:])
        parts = urlsplit(url)
        netloc = parts.netloc
        if self.token in netloc.lower():
            netloc = "school.example"
        elif netloc and netloc.lower() not in VENDOR_HOSTS:
            rest = url.split(netloc, 1)[1].strip("/")
            return f"{parts.scheme}://external.example" + (f"/{self._value(rest)}" if rest else "")
        path = "/".join(self._segment(s) for s in parts.path.split("/"))
        query = "&".join(
            self.map_digits(k)
            + (
                "=" + (self._id(v) if v.isdigit() and is_id_param(k) else self._query_value(v))
                if sep
                else ""
            )
            for k, sep, v in (p.partition("=") for p in parts.query.split("&"))
        )
        return urlunsplit((parts.scheme, netloc, path, query, self._segment(parts.fragment)))

    def _attribute(self, tag: Tag, name: str, value: str) -> str | None:
        kind = attr(tag, "type").lower()
        if name.startswith("on"):
            return None
        if name == "class":
            return value
        if SECRET_ATTR.search(name) or (name == "value" and kind in ("hidden", "password")):
            return ""
        if value.isdigit() and is_id_attr(tag, name):
            return self._id(value)
        if name == "style":
            return self._hosts(self.map_digits(value))
        if name in URL_ATTRS or value.startswith(("http://", "https://", "/", "?")):
            return self.clean_url(value)
        if name == "content" and (tag.has_attr("http-equiv") or attr(tag, "name") == "viewport"):
            return self._hosts(self.map_digits(value))
        if name in TEXT_ATTRS and "<" in value:  # tooltip markup, e.g. the timetable's <br />
            return self.sanitize(value)
        if name in TEXT_ATTRS or (name == "value" and tag.name == "input" and kind in TEXT_INPUTS):
            return self.clean_text(value)
        if name == "value" and LOWER_IDENT.fullmatch(value):
            return self.map_digits(value)
        if name != "value" and IDENT.fullmatch(value):
            return "redacted" if RANDOM_TOKEN.fullmatch(value) else self.map_digits(value)
        return self.clean_text(value)

    # Scripts ----------------------------------------------------------------

    def _json(self, value: object) -> object:
        if isinstance(value, dict):
            return {str(k): self._json(v) for k, v in value.items()}  # type: ignore[reportUnknownVariableType]
        if isinstance(value, list):
            return [self._json(v) for v in value]  # type: ignore[reportUnknownVariableType]
        if isinstance(value, bool) or value is None or isinstance(value, float):
            return value
        if isinstance(value, int):
            return int(self.map_digits(str(value)))
        text = str(value)
        return self.map_digits(text) if LOWER_IDENT.fullmatch(text) else self.clean_text(text)

    def _script(self, source: str) -> str:
        """Drop the script except a calendar `events: [...]` array, sanitized."""
        match = re.search(r"events\s*:\s*\[", source)
        if not match:
            return ""
        events, _ = json.JSONDecoder().raw_decode(source, match.end() - 1)
        return (
            "var calendar = {events: " + json.dumps(self._json(events), ensure_ascii=False) + "};"
        )

    # Pages ------------------------------------------------------------------

    def remember(self, html: str, profile: bool = False) -> None:
        """Add the account owner's name and, on profile pages, form values to the leak check."""
        soup = parse(html)
        for node in soup.select("select[name=uczen] option, li.li_no_hover"):
            for word in WORD.findall(node.get_text(" ")):
                if len(word) >= 3 and not self.keep_re.fullmatch(word):
                    self.secret_names.add(word.lower())
        if profile:
            for field in soup.select("input[value], textarea"):
                value = attr(field, "value") if field.name == "input" else field.get_text()
                if len(value.strip()) >= 4 and not re.fullmatch(r"[\d\s.:/-]*", value):
                    self.secret_texts.add(value.strip())

    def sanitize(self, html: str) -> str:
        self.remember(html)
        soup = parse(html)
        for tag in soup.find_all(True):
            for name, value in list(tag.attrs.items()):
                new = self._attribute(tag, name, str(value))
                if new is None:
                    del tag[name]
                else:
                    tag[name] = new
        for string in list(soup.find_all(string=True)):
            if isinstance(string, Doctype):
                continue
            if isinstance(string, Script):
                string.replace_with(Script(self._script(str(string))))
            elif isinstance(string, Stylesheet):
                string.replace_with(Stylesheet(self._hosts(str(string))))
            elif type(string) is NavigableString or string.__class__.__name__ == "TemplateString":
                string.replace_with(type(string)(self.clean_text(str(string))))
            else:  # comments, declarations, processing instructions
                string.extract()
        return str(soup)


def check_leaks(sanitizer: Sanitizer, outputs: Mapping[str, str]) -> None:
    """Raise LeakError naming the file and the kind of leak, never the value."""
    problems: list[str] = []
    for name, html in outputs.items():
        soup = parse(html)
        text = content(soup)
        runs = letter_runs(content(soup, classes=True))
        blob = " ".join(runs - sanitizer.keep_words)  # a kept word may contain a name word
        found = {
            "school host": int(sanitizer.token in html.lower()),
            "numeric IDs": len((set(re.findall(r"\d{4,}", text)) | ids(soup)) & sanitizer.reserved),
            # Short names must match a whole run; longer ones also inside joined forms.
            "names": sum(n in runs or (len(n) >= 5 and n in blob) for n in sanitizer.secret_names),
            "texts": sum(t in text for t in sanitizer.secret_texts),
        }
        problems += [f"{name}: {n} {kind}" for kind, n in found.items() if n]
    if problems:
        raise LeakError("Leak check failed; nothing was written.\n" + "\n".join(problems))


def files_with_host(token: str, root: Path, files: Iterable[str]) -> list[str]:
    """Files under root whose text contains the school host token (any case)."""
    token = token.lower()
    return [f for f in files if token in (root / f).read_bytes().decode(errors="ignore").lower()]


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Write sanitized HTML fixtures.")
    parser.add_argument("--export", type=Path, default=ROOT / "private-export")
    parser.add_argument("--out", type=Path, default=ROOT / "tests" / "fixtures")
    args = parser.parse_args(argv)
    pages_dir: Path = args.export / "pages"
    out: Path = args.out

    def load(stem: str) -> dict[str, str]:
        path = pages_dir / f"{stem}.json"
        if not path.is_file():
            raise SystemExit(f"Missing saved page {path}. Save it or remove it from SELECTION.")
        return json.loads(path.read_text())

    pages = {stem: load(stem) for _, _, stem, _ in SELECTION}
    host = urlsplit(pages[SELECTION[0][2]]["url"]).hostname or ""
    sanitizer = Sanitizer(
        host, [p["html"] for p in pages.values()], keep=subjects(pages[SUBJECTS_FROM]["html"])
    )
    for path in sorted(pages_dir.glob("*.json")):
        page = json.loads(path.read_text())
        if "edytujprofil" in page["url"]:
            sanitizer.remember(page["html"], profile=True)

    outputs = {
        f"{section}/{name}.html": sanitizer.sanitize(pages[stem]["html"])
        for section, name, stem, _ in SELECTION
    }
    check_leaks(sanitizer, outputs)
    git = ["git", "ls-files", "-z"]
    tracked = subprocess.run(git, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    if found := files_with_host(sanitizer.token, ROOT, filter(None, tracked.split("\0"))):
        raise LeakError("The school host is in tracked files:\n" + "\n".join(found))

    for old in out.glob("*/*.html"):
        old.unlink()
    for name, html in outputs.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_text(html)
    lines = [f"| `{s}/{n}.html` | {s} | {what} |" for s, n, _, what in SELECTION]
    (out / "README.md").write_text(
        "# Test fixtures\n\n"
        "Generated by `tools/sanitize_fixtures.py` from locally saved pages; do not edit by\n"
        "hand. Names are replaced by `OsobaN`, other text by `TekstN`, file names by\n"
        "`plikN.ext`, other URL values by `wartoscN`, the school host by `school.example`,\n"
        "and numeric IDs by new numbers, consistently across all files. UI labels, subject\n"
        "names, dates, numbers and grade marks are kept.\n\n"
        "| File | Section | Shows |\n|---|---|---|\n" + "\n".join(lines) + "\n"
    )
    print(f"Wrote {len(outputs)} fixtures to {out}; leak check passed.")


if __name__ == "__main__":
    main()
