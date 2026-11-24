# mobi-mcp

[English](README.en.md)

Serwer MCP tylko do odczytu dla mobiDziennika (WizjaNet). Pozwala asystentowi,
na przykład Claude, odpowiadać na pytania o oceny, frekwencję, plan lekcji,
wiadomości i zadania z **własnego konta ucznia**.

> Projekt nieoficjalny i edukacyjny. Nie jest powiązany z WizjaNet ani przez
> nią wspierany. Używaj go wyłącznie z własnym kontem. Autor nie
> gwarantuje, że takie użycie jest zgodne z regulaminem szkoły lub dostawcy
> dziennika. Sprawdź to samodzielnie.

## Co potrafi, a czego nie

- Tylko odczyt. Żadne narzędzie niczego nie zmienia na koncie.
- Jedyny skutek uboczny: otwarcie wiadomości (`get_message`) może oznaczyć ją
  jako przeczytaną.
- Obsługuje konta uczniów. Nie obsługuje kont rodziców ani nauczycieli.
- Nie obsługuje logowania dwuskładnikowego (2FA) ani logowania przez inne
  domeny.
- Obsługuje jedno konto na jedną instalację.
- Wyniki są zapisywane lokalnie i odświeżane po krótkim czasie (od 5 minut do
  doby, zależnie od działu).

## Wymagania

- Konto ucznia w mobiDzienniku: adres szkoły, login i hasło.
- Docker z Docker Compose albo [uv](https://docs.astral.sh/uv/) (instaluje
  Pythona 3.14 samodzielnie).
- Do połączenia zdalnego (claude.ai i inne klienty MCP w sieci):
  publiczny adres HTTPS prowadzący do Twojego komputera lub serwera (tunel,
  np. Cloudflare Tunnel, albo własny reverse proxy).

## Instalacja w Dockerze

Nie musisz klonować repozytorium. Wystarczą dwa pliki z ostatniego wydania;
obraz pobiera się z `ghcr.io/alwoodm/mobi-mcp`.

1. Pobierz `compose.yaml` i wzór pliku `.env`:

   ```sh
   mkdir mobi-mcp && cd mobi-mcp
   curl -fsSLO https://github.com/alwoodm/mobi-mcp/releases/latest/download/compose.yaml
   curl -fsSL -o .env https://github.com/alwoodm/mobi-mcp/releases/latest/download/env.example
   chmod 600 .env
   ```

2. Uzupełnij `.env`:

   | Zmienna | Znaczenie |
   |---|---|
   | `MOBI_BASE_URL` | adres szkoły, np. `https://twoja-szkola.mobidziennik.pl`, bez ścieżki |
   | `MOBI_LOGIN`, `MOBI_PASSWORD` | dane konta ucznia |
   | `MOBI_API_KEY` | tajny klucz, co najmniej 32 znaki; wygeneruj go poleceniem poniżej |
   | `MOBI_PUBLIC_URL` | publiczny adres HTTPS serwera, bez ścieżki |

   ```sh
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

3. Uruchom:

   ```sh
   docker compose up -d
   docker compose ps
   ```

   Kontener nie publikuje żadnego portu. Serwer jest dostępny tylko w sieci
   Dockera pod adresem `http://mobi-mcp:8000`. Masz trzy drogi dostępu:

   - **Cloudflare Tunnel z tego samego pliku:** wpisz `TUNNEL_TOKEN` do
     `.env`, skieruj tunel na `http://mobi-mcp:8000` i uruchom
     `docker compose --profile tunnel up -d`.
   - **Własny reverse proxy:** podłącz go do tej samej sieci Dockera.
   - **Port na hoście:** odkomentuj `ports: "8000:8000"` w `compose.yaml`.
     Serwer będzie wtedy widoczny w sieci lokalnej.

   Plik `.env` zawiera hasło, więc nie udostępniaj go i nie dodawaj do Gita.

   Aktualizacja: `docker compose pull && docker compose up -d`. Budowanie
   ze źródeł zamiast pobierania:
   `docker build -t ghcr.io/alwoodm/mobi-mcp:latest .` w sklonowanym repozytorium.

## Użycie lokalne z Claude Code (stdio)

Bez Dockera i bez tunelu:

```sh
uv sync
claude mcp add mobi -- uv run --directory "$PWD" --env-file .env mobi-mcp --transport stdio
claude mcp list
```

W trybie stdio nie jest potrzebny `MOBI_API_KEY` ani `MOBI_PUBLIC_URL`.
Granicą bezpieczeństwa jest konto użytkownika w systemie operacyjnym (każdy, kto może uruchamiać programy na Twoim koncie, ma dostęp do serwera).

## Połączenie zdalne (dowolny klient MCP)

Serwer mówi standardowym protokołem MCP (Streamable HTTP) pod adresem
`https://<twoj-adres>/mcp`. Klient może się uwierzytelnić na dwa sposoby:

- **OAuth** (na przykład claude.ai; klienty, które same rejestrują się na
  serwerze): klient otwiera stronę logowania, a Ty wpisujesz `MOBI_API_KEY`.
- **Nagłówek** `Authorization: Bearer <MOBI_API_KEY>` (Claude Code, Cursor,
  VS Code i inne klienty z konfiguracją w pliku).

Kroki ogólne; nazwy hostów zależą od Ciebie. Punkty 4 i 5 pokazują claude.ai
jako przykład.

1. Uruchom serwer w trybie HTTP: Docker (wyżej) albo
   `uv run --env-file .env mobi-mcp --transport http --port 8000`.
2. Skieruj tunel na serwer (`http://mobi-mcp:8000` w Dockerze,
   `http://localhost:8000` lokalnie). Nie zmieniaj nagłówka Host:
   serwer oczekuje publicznej nazwy. Ustaw ją w `MOBI_PUBLIC_URL`.
3. Sprawdź, że serwer odrzuca żądanie bez tokenu:

   ```sh
   curl -si -X POST https://<twoj-adres>/mcp | head -n 5
   ```

   Powinien odpowiedzieć `401`.
4. W claude.ai: Settings → Connectors → Add custom connector (Ustawienia →
   Konektory → Dodaj własny konektor). Podaj
   nazwę oraz adres `https://<twoj-adres>/mcp`. Pola identyfikatora i sekretu
   klienta zostaw puste, a następnie wybierz Połącz.
5. Pojawi się strona logowania. Wpisz wartość `MOBI_API_KEY` (to nie jest
   hasło do dziennika). Konektor powinien pokazać listę narzędzi.

Klient z nagłówkiem, na przykładzie Claude Code:

```sh
set -a; . ./.env; set +a   # wczytuje MOBI_API_KEY do powłoki
claude mcp add --transport http mobi https://<twoj-adres>/mcp \
  --header "Authorization: Bearer $MOBI_API_KEY"
```

W klientach z plikiem konfiguracyjnym podaj ten sam adres i nagłówek. Nazwy
pól różnią się między klientami, zwykle wygląda to tak:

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

Ograniczenie: klient działający w całości w przeglądarce na innej stronie niż
claude.ai zostanie odrzucony, bo serwer sprawdza nagłówek Origin.

## Narzędzia

Pełny kontrakt: [docs/tools.md](docs/tools.md) (po angielsku).

| Narzędzie | Przykładowe pytanie |
|---|---|
| `get_context` | Kim jestem w dzienniku i jakie mam przedmioty? |
| `get_overview` | Co nowego od zeszłego tygodnia? |
| `list_grades` (oceny) | Jakie mam oceny z fizyki? |
| `get_attendance` (frekwencja) | Ile mam nieobecności w tym miesiącu? |
| `get_timetable` (plan lekcji) | Jaki mam plan na jutro i czy są zastępstwa? |
| `list_messages` (wiadomości) | Czy mam nieprzeczytane wiadomości? |
| `get_message` | Pokaż treść wiadomości o podanym numerze. |
| `list_homework` (zadania domowe) | Co mam zadane na ten tydzień? |
| `get_homework` | Pokaż pełną treść tego zadania. |
| `list_exams` (sprawdziany) | Kiedy mam najbliższy sprawdzian? |
| `list_calendar` (kalendarz) | Co jest w kalendarzu w listopadzie? |
| `get_calendar_event` | Podaj szczegóły tego wydarzenia. |
| `list_announcements` (komunikaty) | Jakie były ostatnie komunikaty szkoły? |
| `list_behavior` (zachowanie) | Jakie mam uwagi i pochwały? |
| `list_files` (baza plików) | Znajdź plik z „regulamin” w nazwie. |
| `download_attachment` | Zapisz ten załącznik na dysku. |
| `read_attachment` | Przeczytaj treść tego załącznika. |

Listy zwracają domyślnie 20 krótkich wierszy. Szczegóły pobierasz osobno dla
jednego identyfikatora.

## Gdzie są dane i jak je usunąć

Wszystko leży w katalogu danych (`MOBI_DATA_DIR`; w Dockerze to wolumen
`mobi-data`, lokalnie `./data`): plik `mobi.sqlite` z zapisanymi wynikami i
tokenami połączonych klientów (zahaszowanymi) oraz podkatalog `files/` z
pobranymi załącznikami. Serwer nie zapisuje hasła do dziennika.

Usunięcie danych:

```sh
docker compose down -v   # Docker: usuwa też wolumen z danymi
rm -r data               # uruchomienie lokalne
```

Po usunięciu danych klienty zalogowane przez OAuth trzeba połączyć ponownie.

## Rozwiązywanie problemów

- **Błędne hasło.** Serwer nie ponawia logowania automatycznie, żeby nie
  zablokować konta. Popraw `MOBI_LOGIN` lub `MOBI_PASSWORD` i uruchom serwer
  ponownie (`docker compose up -d`).
- **Zmienił się układ strony.** Gdy szkoła lub dostawca zmieni wygląd
  dziennika, narzędzie zgłasza błąd zamiast pustej listy. Zgłoś problem w
  repozytorium, najlepiej bez danych osobowych.
- **Stary czas `as of <czas>`.** Dane pochodzą z pamięci podręcznej. Poproś
  asystenta o odświeżenie (`refresh=true`).
- **Napis `STALE`.** Serwer szkoły nie odpowiada, a odpowiedź to ostatni
  zapis. Odświeżenie nie pomoże; poczekaj i spróbuj później.
- **„For --transport http set MOBI_API_KEY” albo „…set MOBI_PUBLIC_URL”.**
  Tryb HTTP wymaga obu zmiennych; klucz musi mieć co najmniej 32 znaki.
- **„Set MOBI_BASE_URL, MOBI_LOGIN and MOBI_PASSWORD”.** Uzupełnij `.env`.
- **„MOBI_BASE_URL must be an HTTPS address with no path”.** Podaj samo
  `https://host`, bez ścieżki.
- **Serwer odpowiada 421.** Nagłówek Host nie zgadza się z
  `MOBI_PUBLIC_URL`. Popraw adres lub konfigurację tunelu.

## Dokumentacja

- [Architektura](docs/architecture.md), [kontrakt narzędzi](docs/tools.md),
  [decyzje (ADR)](docs/adr/README.md), [plan rozwoju](docs/roadmap.md) (po angielsku)
- [Dokumentacja pobierania danych i projektu SQL](docs/readme.md)
- [Odczyt przez przeglądarkę lub Playwright](docs/scraping-runbook.md)
- [Sesja, endpointy i zwykłe żądania HTTP](docs/http-reference.md)
- [Osobne przepisy dla każdego działu](docs/extraction-recipes.md)
- [Model danych SQL (projekt)](docs/sql-design.md)

Sprawdzenie projektu przed zmianą kodu: `./check.sh`.
