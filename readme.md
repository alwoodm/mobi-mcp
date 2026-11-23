# mobi-mcp

[English](README.en.md)

Serwer MCP tylko do odczytu dla mobiDziennika (WizjaNet). Pozwala asystentowi
takiemu jak Claude odpowiadać na pytania o oceny, frekwencję, plan lekcji,
wiadomości i zadania z **własnego konta ucznia**.

**Stan:** w budowie. Działa logowanie i odczyt ocen; serwer MCP i pozostałe
działy powstają według [planu](docs/roadmap.md).

> Projekt nieoficjalny i edukacyjny. Nie jest powiązany z WizjaNet ani przez
> nią wspierany. Używaj wyłącznie z własnym kontem.

## Dokumentacja

- [Architektura](docs/architecture.md), [kontrakt narzędzi](docs/tools.md), [decyzje (ADR)](docs/adr/README.md), [plan rozwoju](docs/roadmap.md) — po angielsku
- [Dokumentacja pobierania danych i projektu SQL](docs/readme.md)
- [Odczyt przez przeglądarkę lub Playwright](docs/scraping-runbook.md)
- [Sesja, endpointy i zwykłe żądania HTTP](docs/http-reference.md)
- [Osobne przepisy dla każdego działu](docs/extraction-recipes.md)
- [Model danych SQL — projekt bez utworzonej bazy](docs/sql-design.md)

Prywatne eksporty i raporty znajdują się lokalnie w `private-export/` i `analysis/`, poza Git.

## PoC: pobranie ocen

`get_grades.py` loguje się przez zaobserwowany formularz (`login`, `haslo`),
pobiera `/mobile/oceny` i wyświetla oceny pogrupowane według przedmiotów.
Każdy wpis zawiera ocenę, wagę i dostępny opis/komentarz. Anulowane oceny są oznaczone. Bez bazy, API i MCP.
Wymaga Python >=3.11 oraz `uv`.

1. Skopiuj `.env.example` do `.env` i wpisz adres szkoły, login oraz hasło.
2. Uruchom z katalogu repo:

```sh
uv run --env-file .env python get_grades.py
```

`.env` jest ignorowany przez Git. Skrypt nie zapisuje sesji ani hasła.
Pełny JSON uzyskasz przez `uv run --env-file .env python get_grades.py --json`.

Wynik zawiera prywatne dane — ewentualne eksporty zapisuj w ignorowanym `exports/`.
Błędy trafiają na stderr z kodem wyjścia 1; nie są pustą listą ocen.

Zakres: oceny cząstkowe faktycznie obecne w bieżącym mobilnym widoku.
Nie oznacza to wszystkich lat ani ocen klasyfikacyjnych. Zachowujemy tekst
oceny, ID, przedmiot, kontekst okresu, przekreślenie i źródłowe szczegóły.
Nie przeliczamy samodzielnie `4+` na liczbę. Nieznany widok jest błędem.
MFA i logowanie przez inne domeny nie są obsługiwane; nie ponawiamy haseł automatycznie.

Walidacja: testy syntetyczne oraz lokalny zapis strony z 71 ocenami.
Użytkownik potwierdził działanie logowania i pobrania ocen na żywo.
Automatyczne testy nie korzystają z prawdziwych danych logowania.

```sh
uv run python -m unittest discover -s tests
```

Implementacja korzysta z HTTPX 0.28.1 i Beautiful Soup 4.15.0 (wersje w `uv.lock`).
Dokumentacja sprawdzona przez Context7: [HTTPX](https://github.com/encode/httpx/blob/0.28.1/docs/quickstart.md),
[Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/).

## Struktura kodu i modele

- `mobidziennik/client.py` — sesja HTTP, logowanie i `get_grades()`.
- `mobidziennik/parser.py` — odczyt HTML do listy modeli `Grade`.
- `mobidziennik/normalization.py` — interpretacja jawnych wartości i polskich dat.
- `mobidziennik/models/` — wspólne modele Pydantic v2 dla działów dziennika.
- `mobidziennik/formatting.py` i `cli.py` — prezentacja i obsługa komendy.
- `get_grades.py` — dotychczasowy punkt uruchomienia.

JSON zawiera teraz także `numeric_value`, `weight`, `weight_label`,
`counts_toward_average`, `teacher`, `entered_at`, `lesson_date` i `comment`.
Brakujące wartości są `null`; zero i `false` pozostają odrębnymi wartościami.
`details` zachowuje oryginalne teksty. Daty wpisania mają strefę Europe/Warsaw,
a data lekcji pozostaje datą. Nie wyliczamy wartości liczbowej ze znaku oceny.
Wartości `Decimal` są serializowane do JSON jako tekst, aby zachować dokładność.
Niepoprawne wartości są błędem walidacji, nie są po cichu pomijane.

Wersja Pydantic z lockfile: 2.14.3. Implementacja oparta na dokumentacji
[Pydantic v2.14.1](https://github.com/pydantic/pydantic/blob/v2.14.1/docs/concepts/models.md)
sprawdzonej przez Context7. API, baza i MCP pozostają kolejnymi etapami.

Opis kontraktów, zakresu i ograniczeń: [Modele domenowe](docs/domain-models.md).
