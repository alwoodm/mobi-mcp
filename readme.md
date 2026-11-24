# mobi-mcp

[English](README.en.md)

Serwer MCP tylko do odczytu dla mobiDziennika. Pozwala asystentowi AI
odpowiadać na pytania o oceny, frekwencję, plan lekcji, wiadomości i zadania
z **Twojego konta ucznia**.

> Projekt nieoficjalny i edukacyjny, niepowiązany z WizjaNet. Używaj go tylko
> z własnym kontem i sam sprawdź, czy pozwala na to regulamin szkoły i
> dostawcy dziennika.

## Ograniczenia

- Tylko odczyt. Jedyny skutek uboczny: otwarcie wiadomości może oznaczyć ją
  jako przeczytaną.
- Jedno konto ucznia na instalację. Bez kont rodziców i nauczycieli.
- Bez logowania dwuskładnikowego (2FA).

## Instalacja (Docker)

Nie trzeba klonować repozytorium.

```sh
mkdir mobi-mcp && cd mobi-mcp
curl -fsSLO https://github.com/alwoodm/mobi-mcp/releases/latest/download/compose.yaml
curl -fsSL -o .env https://github.com/alwoodm/mobi-mcp/releases/latest/download/env.example
chmod 600 .env
```

Uzupełnij `.env`:

| Zmienna | Znaczenie |
|---|---|
| `MOBI_BASE_URL` | adres szkoły, np. `https://twoja-szkola.mobidziennik.pl` |
| `MOBI_LOGIN`, `MOBI_PASSWORD` | dane konta ucznia |
| `MOBI_API_KEY` | Twój tajny klucz do serwera, co najmniej 32 znaki |
| `MOBI_PUBLIC_URL` | publiczny adres HTTPS serwera, bez ścieżki |

Klucz wygenerujesz poleceniem `openssl rand -hex 32`.

```sh
docker compose up -d
```

Kontener nie publikuje portu. Serwer działa w sieci Dockera pod
`http://mobi-mcp:8000`. Wystaw go jednym z trzech sposobów:

- **Cloudflare Tunnel:** wpisz `TUNNEL_TOKEN` do `.env`, skieruj tunel na
  `http://mobi-mcp:8000` i uruchom `docker compose --profile tunnel up -d`.
- **Własny reverse proxy** w tej samej sieci Dockera.
- **Port na hoście:** odkomentuj `ports` w `compose.yaml`.

Nie zmieniaj nagłówka Host po drodze: serwer oczekuje nazwy z `MOBI_PUBLIC_URL`.

Aktualizacja: `docker compose pull && docker compose up -d`.

## Podłączenie klienta MCP

Adres serwera: `https://<twoj-adres>/mcp`. Działają dwa sposoby logowania.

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

Te same dane jako JSON, tylko do odczytu, pod `https://<twoj-adres>/api/v1`
(np. `/api/v1/grades`). Każde zapytanie wymaga nagłówka
`Authorization: Bearer <MOBI_API_KEY>`. Endpointy: [docs/api.md](docs/api.md).

## Bez Dockera (stdio)

Lokalnie, bez tunelu i bez klucza. Wymaga [uv](https://docs.astral.sh/uv/)
i sklonowanego repozytorium z plikiem `.env`:

```sh
claude mcp add mobi -- uv run --directory "$PWD" --env-file .env mobi-mcp --transport stdio
```

## Narzędzia

| Narzędzie | Co zwraca |
|---|---|
| `get_context` | uczeń, klasa, okres, przedmioty |
| `get_overview` | co nowego od ostatniego razu |
| `list_grades` | oceny |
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

## Dane

Wyniki, tokeny klientów (zahaszowane) i pobrane załączniki leżą w wolumenie
`mobi-data` (lokalnie w `./data`). Hasło do dziennika nie jest zapisywane.
Usunięcie: `docker compose down -v`.

## Problemy

| Objaw | Co zrobić |
|---|---|
| Błędne hasło | Popraw `.env` i uruchom ponownie. Serwer nie ponawia logowania, żeby nie zablokować konta. |
| Błąd „unknown layout” | Dziennik zmienił wygląd strony. Zgłoś to w repozytorium, bez danych osobowych. |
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

Przed zmianą kodu: `uv sync && ./check.sh`.

## Licencja

[MIT](LICENSE)
