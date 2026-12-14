# mobi-mcp

[![Verify](https://github.com/alwoodm/mobi-mcp/actions/workflows/verify.yml/badge.svg)](https://github.com/alwoodm/mobi-mcp/actions/workflows/verify.yml)

[English](README.en.md)

Zapytaj swojego asystenta AI o szkołę, a on sam sprawdzi to w mobiDzienniku:

- „Jaką nową ocenę dostałem z polskiego?”
- „Co mam zadane na ten tydzień?”
- „Czy jutro są jakieś zastępstwa?”
- „Kiedy mam najbliższy sprawdzian i z czego?”
- „Przeczytaj załącznik z ostatniej wiadomości od wychowawcy.”

mobi-mcp to mały serwer, który loguje się na **Twoje konto ucznia** i
udostępnia jego dane asystentowi (Claude, Cursor i inne programy obsługujące
[MCP](https://modelcontextprotocol.io)). Uruchamiasz go u siebie, więc hasło
i dane nie trafiają do nikogo innego.

> Projekt nieoficjalny i edukacyjny, niepowiązany z WizjaNet. Używaj go tylko
> z własnym kontem i sam sprawdź, czy pozwala na to regulamin szkoły i
> dostawcy dziennika.

## Co warto wiedzieć na start

- **Niczego nie zmienia.** Serwer tylko czyta. Nie wyśle wiadomości, nie odda
  zadania, nie zmieni ustawień. Jedyny wyjątek: otwarta wiadomość może się
  oznaczyć jako przeczytana.
- **Jedno konto ucznia.** Konta rodziców i nauczycieli nie są obsługiwane.
- **Bez logowania dwuskładnikowego (2FA).**

## Instalacja (Docker)

Potrzebujesz komputera lub serwera z Dockerem. Repozytorium nie trzeba
pobierać.

**1.** Zapisz poniższy plik jako `compose.yaml` i wpisz swoje wartości:

```yaml
services:
  mobi-mcp:
    image: ghcr.io/alwoodm/mobi-mcp:latest
    environment:
      MOBI_BASE_URL: https://twoja-szkola.mobidziennik.pl  # adres szkoły
      MOBI_LOGIN: twoj-login                               # konto ucznia
      MOBI_PASSWORD: "twoje-haslo"
      MOBI_API_KEY: "wklej-wynik-openssl-rand-hex-32"      # Twój klucz do serwera, min. 32 znaki
      MOBI_PUBLIC_URL: https://mobi.example                # publiczny adres HTTPS, bez ścieżki
    volumes:
      - mobi-data:/data
    restart: unless-stopped

volumes:
  mobi-data:
```

**2.** Uruchom:

```sh
chmod 600 compose.yaml   # plik zawiera hasło
docker compose up -d
```

**3.** Wystaw serwer na zewnątrz, jeśli chcesz używać go spoza domu.

Kontener nie publikuje portu. Serwer działa w sieci Dockera pod
`http://mobi-mcp:8000`. Wystaw go tunelem lub reverse proxy w tej samej sieci
albo dodaj do usługi `ports: ["8000:8000"]`.

Nie zmieniaj nagłówka Host po drodze: serwer oczekuje nazwy z `MOBI_PUBLIC_URL`.

Aktualizacja: `docker compose pull && docker compose up -d`.

Budowanie ze źródeł: sklonuj repozytorium, skopiuj `.env.example` do `.env`
i uruchom `docker compose up -d --build`. Ten wariant publikuje port 8000.

## Podłączenie asystenta

Adres serwera to `https://<twoj-adres>/mcp`. Asystent może się zalogować na
dwa sposoby, zależnie od programu.

**OAuth** (np. claude.ai): dodaj własny konektor z tym adresem, pola
identyfikatora i sekretu zostaw puste. Na stronie logowania wpisz
`MOBI_API_KEY`.

**Nagłówek** (np. Claude Code, Cursor, VS Code):

```sh
claude mcp add --transport http mobi https://<twoj-adres>/mcp \
  --header "Authorization: Bearer <MOBI_API_KEY>"
```

```json
{
  "mcpServers": {
    "mobi": {
      "url": "https://<twoj-adres>/mcp",
      "headers": { "Authorization": "Bearer <MOBI_API_KEY>" }
    }
  }
}
```

Nazwy pól w pliku konfiguracyjnym różnią się między klientami.

## REST API

Chcesz zbudować własną stronę albo aplikację? Te same dane są dostępne jako
JSON, tylko do odczytu, pod `https://<twoj-adres>/api/v1`
(np. `/api/v1/grades`). Każde zapytanie wymaga nagłówka
`Authorization: Bearer <MOBI_API_KEY>`. Endpointy: [docs/api.md](docs/api.md).

## Bez Dockera (stdio)

Lokalnie, bez tunelu i bez klucza. Wymaga [uv](https://docs.astral.sh/uv/)
i sklonowanego repozytorium z plikiem `.env`:

```sh
claude mcp add mobi -- uv run --directory "$PWD" --env-file .env mobi-mcp --transport stdio
```

## Co asystent potrafi sprawdzić

Nie musisz znać tych nazw: asystent sam wybiera właściwe narzędzie.

| Narzędzie | Co zwraca |
|---|---|
| `get_context` | uczeń, klasa, okres, przedmioty |
| `get_overview` | co nowego od ostatniego razu |
| `list_grades` | oceny i średnie ważone |
| `get_attendance` | frekwencja |
| `get_timetable` | plan lekcji i zastępstwa |
| `list_messages`, `get_message` | wiadomości |
| `list_homework`, `get_homework` | zadania domowe |
| `list_exams` | sprawdziany |
| `list_calendar`, `get_calendar_event` | kalendarz |
| `list_announcements` | komunikaty |
| `list_behavior` | zachowanie |
| `list_files` | baza plików |
| `download_attachment`, `read_attachment` | załączniki |

Filtry i format odpowiedzi: [docs/tools.md](docs/tools.md).

`download_attachment` zwraca link do pobrania pliku. Link działa bez logowania
przez 7 dni, więc traktuj go jak hasło do tego pliku. Zmiana `MOBI_API_KEY`
unieważnia wszystkie linki.

## Gdzie są moje dane

Wyniki, tokeny klientów (zahaszowane) i pobrane załączniki leżą w wolumenie
`mobi-data` (lokalnie w `./data`). Hasło do dziennika nie jest zapisywane.
Usunięcie: `docker compose down -v`.

## Coś nie działa

| Objaw | Co zrobić |
|---|---|
| Błędne hasło | Popraw `.env` i uruchom ponownie. Serwer nie ponawia logowania, żeby nie zablokować konta. |
| Błąd „unknown layout” | Dziennik zmienił wygląd strony. [Zgłoś to](https://github.com/alwoodm/mobi-mcp/issues), bez danych osobowych. Serwer zapisuje taką stronę w folderze `unrecognized` w wolumenie danych; zawiera ona Twoje dane, więc nie wklejaj jej publicznie. |
| Strona logowania odrzuca dobry klucz | Po 5 błędnych kluczach logowanie przez OAuth jest wstrzymane na 15 minut dla wszystkich. Poczekaj. Nagłówek `Authorization` działa dalej. |
| Napis `STALE` | Serwer szkoły nie odpowiada; widzisz ostatni zapis. Spróbuj później. |
| Stare dane | Poproś asystenta o odświeżenie (`refresh=true`). |
| Odpowiedź 421 | Nagłówek Host nie zgadza się z `MOBI_PUBLIC_URL`. |

## Dokumentacja (po angielsku)

[Architektura](docs/architecture.md) ·
[narzędzia](docs/tools.md) ·
[REST API](docs/api.md) ·
[strony dziennika](docs/http-reference.md) ·
[decyzje](docs/adr/README.md) ·
[plan rozwoju](docs/roadmap.md)

Przed zmianą kodu: `uv sync && scripts/check.sh`.

Błąd bezpieczeństwa zgłoś prywatnie: [SECURITY.md](SECURITY.md).

## Licencja

[MIT](LICENSE)
