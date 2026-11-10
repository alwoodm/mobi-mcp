# REA — opcjonalny, historyczny sposób pobierania

Dwa ogólne konwertery z instrukcji są dołączone w `docs/examples/`. Pozostałe skrypty pierwszej analizy opisano historycznie; ich lokalne kopie w `analysis/` oraz rzeczywiste dane konta nie są częścią repozytorium.

Główna dokumentacja nie wymaga REA: [instrukcja standardowa](scraping-runbook.md). Ten dokument zachowuje wcześniejszy przepływ i ograniczenia narzędzia użytego podczas pierwszej analizy. Jego przykłady załączników i szczegółowe przepisy są zachowane w [rea-extraction-notes.md](rea-extraction-notes.md).

## Stan rozwiązania

Zapisano mapę stron, działające przykłady wywołań, narzędzia do konwersji wyników i procedury dla poszczególnych działów. **Nie ma jeszcze kompletnego, ogólnego scrapera z jedną komendą do wszystkich danych.** Część pierwotnych skryptów jest związana z układem i nazwami plików pierwszego eksportu.

Nowy przepływ do jednej lub kilku stron:

```text
własna sesja Chrome
  → aktualny target CDP
  → wybrany scenariusz REA
  → prywatny wynik JSON
  → normalize_rea_capture.py
  → snapshoty bez skryptów i znanych pól sekretów
  → extract_saved_pages.py --root KATALOG
  → tekst, tabele, odnośniki i formularze
```

Nie trzeba ponownie pobierać całego konta, aby sprawdzić jedną informację.

Jeżeli wystarcza stan z dotychczasowego eksportu, zacznij od `private-export/overview.html`, `grades.json`, `messages.json` albo `index.json`. To odczyt lokalny i nie wymaga przeglądarki. Zawsze podaj datę danych; wynik z archiwalnego eksportu nie staje się aktualny tylko dlatego, że odczytano go dzisiaj.

## 1. Przygotuj przeglądarkę

Na macOS uruchom osobny profil Chrome:

```sh
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/Library/Application Support/Mobi-ReadOnly-Review" \
  "https://school.example/"
```

Zaloguj się ręcznie. Nie umieszczaj hasła ani cookies w plikach scenariuszy. Zostaw w tym profilu wyłącznie strony potrzebne do tej pracy. Podczas sekwencji pobierania nie nawiguj równocześnie w analizowanej karcie.

Sprawdź lokalne narzędzia:

```sh
rea --version
python3 --version
```

Dodatkowe skrypty CDP wymagają Node.js 22 z wbudowanym WebSocket; podstawowy przepływ przez REA i Python nie wymaga ich uruchamiania.

## 2. Utwórz osobny katalog przebiegu

Polecenia wykonuj z katalogu repozytorium:

```sh
umask 077
RUN_DIR="private-export/runs/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$RUN_DIR"
chmod 700 "$RUN_DIR"
```

Nie używaj nazw bieżących plików eksportu jako miejsca dla nowego surowego wyniku. Całe `private-export/` jest ignorowane przez Git.

## 3. Odkryj aktualną kartę

```sh
rea list-browser-targets http://127.0.0.1:9222 \
  --allowed-origins '["https://school.example"]' \
  --format json --full-output > "$RUN_DIR/targets.json"
```

W poprawnym wyniku CLI szukaj `data.normalized_result.targets`. Wybierz właściwą stronę i jej `target_id`. Nie zakładaj, że identyfikator z poprzedniej sesji nadal działa.

Pasywne `inspect_web_page` w MCP może obejrzeć bieżącą stronę bez nawigowania. `capture_browser_scenario` jest potrzebne do przejścia na inny widok lub zachowania pełnego DOM. Jego `start_url` **nawiguje kartę** — nie jest samą etykietą.

## 4. Pobierz jedną informację: przykład frekwencji

Skopiuj szablon:

```sh
cp docs/examples/rea-page.json "$RUN_DIR/input.json"
```

W `input.json` zastąp `WSTAW_AKTUALNY_TARGET_ID` identyfikatorem z kroku 3. Domyślny adres to `/dziennik/statystykafrekwencji`.

Uruchom:

```sh
rea capture-browser-scenario "$RUN_DIR/input.json" \
  --format json --full-output > "$RUN_DIR/raw-capture.json"

python3 docs/examples/normalize_rea_capture.py \
  --input "$RUN_DIR/raw-capture.json" \
  --output "$RUN_DIR"

python3 docs/examples/extract_saved_pages.py --root "$RUN_DIR"
```

Wyniki:

| Plik/katalog | Zawartość |
| --- | --- |
| `pages/*.json` | Oczyszczony DOM, URL, status i identyfikator dowodu |
| `text/*.txt` | Tekst strony, również z części szablonów ukrytych w DOM |
| `data/*.json` | Tabele, adnotacje, odnośniki i formularze |
| `index.json` | Lista zapisanych snapshotów |
| `capture-*.json` | Kompletność wywołania, braki, błędy i ograniczenia REA |

Dla frekwencji odczytaj w `data/*.json` tabelę z podsumowaniem i właściwą kolumnę „Cały rok” albo okres. Sam tekst potrafi sklejać sąsiednie komórki tabeli, dlatego do liczb używaj komórek tabeli lub struktury DOM.

Surowy wynik REA może zawierać osobiste dane oraz pola techniczne w HTML. Normalizator usuwa skrypty, obsługę zdarzeń, znane atrybuty tokenów oraz wartości pól ukrytych i haseł; nie jest uniwersalnym wykrywaczem sekretów. Po sprawdzeniu poprawności snapshotów usuń tymczasowy surowy plik, jeśli nie jest potrzebny do diagnostyki. Nie publikuj surowych wyników w repozytorium.

## 5. Zmień dział albo pobierz kilka widoków

Dla jednej strony zmień tylko `start_url.url` w szablonie. Wybierz adres z [przepisów](rea-extraction-notes.md), a nie z niezweryfikowanej listy zgadywanych endpointów.

Dla kilku widoków użyj `rea-navigation.json`: każda akcja `goto` ma własny `step_id`, a `after_each_step` zapisuje osobny snapshot. Parametry URL można podawać jako jawne wartości w `query`. Nazwy `step_id` powinny opisywać dział i zakres, np. `attendance_2026_11_09`.

Krótki `wait_for_timeout` jest tylko okresem uspokojenia strony. Nie dowodzi, że wszystkie dane asynchroniczne już się pojawiły. Przy dynamicznych widokach poczekaj na konkretny element przez `wait_for`, a następnie zapisz końcowy DOM. Zawsze sprawdź zakres widoczny w wyniku.

## 6. Zasady dla powtórnych pobrań

1. Potwierdź konto, rolę i rok szkolny.
2. Odkryj identyfikatory, tygodnie i paginację z aktualnego UI. Nie enumeruj obcych rekordów.
3. Zapisz listę planowanych odczytów i oczekiwany zakres.
4. Pobieraj sekwencyjnie, w niewielkich partiach.
5. Zachowaj oryginalne identyfikatory jako tekst, datę obserwacji i źródło.
6. Sprawdź status, faktyczny końcowy URL i treść. HTTP 200 może zawierać stronę logowania albo pusty fragment.
7. Oddziel „pobrano zero rekordów” od „nie udało się pobrać”.
8. Zapisz braki i nie utożsamiaj ich z usunięciem rekordów.

Odczyty wiadomości mogą oznaczać je jako przeczytane. W pierwszym eksporcie użytkownik wyraził na to zgodę; ogólny scraper powinien mieć to jako jawną opcję, a nie ukryte zachowanie. Nie aktywuj usuwania, archiwizacji, gwiazdek, odpowiedzi, wysyłki, usprawiedliwień, statusu wykonania zadania, wpłat ani ustawień konta.

Nie klasyfikuj operacji wyłącznie po metodzie HTTP. W tej aplikacji część operacji zmieniających stan występuje w GET, a odczyt szczegółów kalendarza używa POST.

## 7. Załączniki

Użyj `rea-attachment.json`, podstawiając aktualny `target_id` i **dokładny odnośnik do pliku znaleziony w UI**. Wywołanie `request` wykonuje GET w sesji przeglądarki, bez kopiowania cookies do skryptu.

Wynik pobieraj przez CLI do pliku lokalnego. `normalize_rea_capture.py` służy do DOM i celowo odrzuci wywołanie zawierające wyłącznie dane binarne. Dla plików wykonaj procedurę z rozdziału „Załączniki i biblioteka plików” w przepisach.

## 8. Znane problemy i naprawa

| Problem | Postępowanie |
| --- | --- |
| Brak połączenia z 9222 | Sprawdź osobne okno Chrome i jego uruchomienie z portem debugowania |
| Nieaktualny `target_id` | Ponownie wykonaj `list-browser-targets` |
| Przekierowanie na logowanie | Przerwij kolekcję i zaloguj się ręcznie; nie zapisuj tego jako danych działu |
| Brak DOM po zmianie selecta/nawigacji | Rozdziel zmianę widoku i stabilny odczyt; sprawdź stan strony, zamiast ponawiać niezmienioną sekwencję |
| REA `invalid_protocol_value` na stronie z edytorem | Użyj pasywnego tekstu dostępności albo oznaczonego fallbacku CDP; pierwotny przykład to `capture_editor_pages.mjs` |
| Brak treści pliku z powodu limitu | Sprawdź `events.omissions`, `body.state` i konkretne budżety, nie tylko status akcji |
| Wynik większy niż limit transportu MCP | Wyeksportuj zachowany dowód przez narzędzie MCP `export_evidence_bundle` albo zapisz pełny wynik przez CLI; nie powtarzaj już zakończonego pobrania bez potrzeby |
| Nieobsługiwany endpoint/metoda | Wróć do rzeczywistego handlera UI i jego parametrów; pusty GET nie dowodzi braku danych |

Zmiana budżetu analizy nie zwiększa automatycznie limitu odpowiedzi MCP ani timeoutu klienta. Kieruj się dokładnym komunikatem REA. Pełny eksport dowodów może zawierać inne materiały sesji — wyodrębnij potrzebne rekordy, a tymczasowy kontener usuń po weryfikacji.

## 9. Co można uruchamiać ponownie, a co wymaga dostosowania

| Narzędzie | Stan |
| --- | --- |
| `normalize_rea_capture.py` | Ogólna konwersja JSON scenariusza CLI/MCP do wybranego katalogu |
| `extract_saved_pages.py --root ...` | Ogólne wydzielenie tekstu, tabel i odnośników z tych snapshotów |
| `summarize_saved_records.py` | Pierwszy eksport: zależy od konkretnej nazwy pliku ocen i wzorców plików wiadomości |
| `capture_editor_pages.mjs` | Fallback z pierwszego eksportu: stały target, kolejka i wąska lista dozwolonych ścieżek |
| `read_calendar_details.mjs` | Stały target; odczytuje identyfikatory z istniejącego pliku wydarzeń |
| `save_captured_attachments.py` | Oczekuje przygotowanego indeksu i kontenerów odpowiedzi; sam nie odkrywa ani nie pobiera plików |
| `build_export_overview.py` | Buduje przegląd pierwszego eksportu; wymaga jego nazw plików i części stałych opisów |

Nie uruchamiaj ostatnich pięciu skryptów na nowym przebiegu bez dostosowania ścieżek i konfiguracji. Ich stałe liczby/etykiety nie są kontrolą kompletności nowego pobrania.

## Źródła techniczne

Składnię REA sprawdzono w lokalnym CLI 6.8.0 i bieżących kontraktach narzędzi. Fallbacki korzystają z [CDP DOM](https://chromedevtools.github.io/devtools-protocol/tot/DOM/), [CDP Runtime](https://chromedevtools.github.io/devtools-protocol/tot/Runtime/) i [WebSocket w Node.js 22](https://nodejs.org/docs/latest-v22.x/api/globals.html#class-websocket). Endpointy aplikacji są obserwacjami konkretnego wdrożenia, nie publiczną specyfikacją API.
