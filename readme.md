# mobi-mcp
WizjaNet - Mobidziennik - web scrapper + mcp server

## Dokumentacja

- [Dokumentacja pobierania danych i projektu SQL — bez wymogu REA](docs/readme.md)
- [Odczyt przez przeglądarkę lub Playwright](docs/scraping-runbook.md)
- [Sesja, endpointy i zwykłe żądania HTTP](docs/http-reference.md)
- [Osobne przepisy dla każdego działu](docs/extraction-recipes.md)
- [Model danych SQL — projekt bez utworzonej bazy](docs/sql-design.md)

Prywatne eksporty i raporty znajdują się lokalnie w `private-export/` i `analysis/`, poza Git. Projekt
zawiera narzędzia badawcze i dokumentację; nie jest jeszcze kompletnym scraperem
ani działającym serwerem MCP.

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
