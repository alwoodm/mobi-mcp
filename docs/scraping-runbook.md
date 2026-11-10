# Pobieranie danych bez REA

**REA nie jest wymagane.** Dane pochodzą ze stron HTML i żądań wykonywanych przez mobiDziennik w zalogowanej sesji. Wystarczy zwykła przeglądarka, automatyzacja przeglądarki albo klient HTTP z prawidłową sesją.

To dokumentacja pobierania i parsowania. Repozytorium nie zawiera jeszcze kompletnego klienta wszystkich działów ani oficjalnego API producenta. Nie utworzono bazy SQL.

## Wybierz sposób odczytu

| Sposób | Zastosowanie |
| --- | --- |
| Ręczny odczyt i DevTools | Jedna informacja, tabela, lista odnośników; wystarczy zalogowana strona |
| Playwright lub inne narzędzie automatyzacji | Powtarzalna nawigacja, dynamiczny DOM, szablony szczegółów |
| Uwierzytelnione HTTP | HTML renderowany przez serwer, fragmenty szczegółów, pliki |
| Istniejący eksport | Odczyt lokalny bez logowania, jeśli wystarcza stan z daty eksportu |

Zwykłe `fetch` w Node.js, `curl` albo klient HTTP nie korzystają automatycznie z logowania w Chrome. W przykładach używamy istniejącej sesji, bez kopiowania cookies do kodu. Szczegóły: [http-reference.md](http-reference.md).

## 1. Odczyt lokalny

Otwórz `private-export/overview.html`, `grades.json`, `messages.json`, `calendar-events.json` lub `index.json`. Zawsze podaj datę danych: starszy eksport nie staje się aktualny przez ponowne otwarcie pliku.

## 2. Przygotowanie sesji

Do ręcznego odczytu wystarczy normalnie zalogować się w przeglądarce. Nie potrzeba REA ani portu debugowania.

Przykład Playwright poniżej podłącza się do osobnego Chrome. Na macOS uruchom:

```sh
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/Library/Application Support/Mobi-ReadOnly-Review" \
  "https://school.example/"
```

Zaloguj się ręcznie i zostaw jedną kartę szkoły. Nie nawiguj w niej równocześnie ze skryptem. CDP jest protokołem podłączenia do Chrome, niezależnym od REA. Alternatywny program może sam uruchamiać osobny profil i nie używać CDP.

Nie zapisuj haseł, cookies ani tokenów w repozytorium. Profil przeglądarki przechowuje lokalny stan logowania.

## 3. Jedna tabela bez instalowania narzędzi

1. Otwórz `/dziennik/statystykafrekwencji`.
2. Sprawdź konto, rok i zakres na stronie.
3. Otwórz DevTools → Console i wykonaj własny kod odczytu:

```js
const tables = Array.from(document.querySelectorAll('#content table'), table => ({
  rows: Array.from(table.rows, row => ({
    cells: Array.from(row.cells, cell => ({
      text: cell.textContent.replace(/\s+/g, ' ').trim(),
      colspan: cell.colSpan,
      rowspan: cell.rowSpan,
    })),
  })),
}));
console.log(JSON.stringify(tables, null, 2));
```

Ten kod czyta już załadowany DOM. Nie zmienia adresu strony, nie otwiera wiadomości i nie wysyła formularzy. Nie wykonuj kodu znalezionego w treści wiadomości lub pobranych dokumentów.

W zestawieniu frekwencji wybierz wiersz `Podsumowanie`, właściwą grupę nagłówków, np. `Cały rok`, i kolumnę procentową. Zachowanie `colspan`/`rowspan` zapobiega pomyleniu scalonych nagłówków. Nie odczytuj liczników ze sklejonego tekstu sąsiednich komórek.

## 4. Przykład Playwright bez REA

[read-attendance.mjs](examples/read-attendance.mjs) odczytuje tabele frekwencji i zapisuje JSON. Korzysta tylko z Playwright i Node.js; nie jest scraperem całego konta.

Przygotuj odizolowany katalog poza Git:

```sh
umask 077
mkdir -p private-export/playwright-example
chmod 700 private-export/playwright-example
cp docs/examples/read-attendance.mjs private-export/playwright-example/
cd private-export/playwright-example
npm init -y
npm install playwright@1.64.1
node read-attendance.mjs
```

Przykład opracowano dla Node.js 22 i API Playwright 1.64.1. Łączy się z istniejącym Chrome; nie wymaga pobierania dodatkowej przeglądarki. Sama dokumentacja nie instaluje pakietów.

Wynik `attendance-tables-*.json` zawiera czas, URL i komórki tabel wraz z informacją o scaleniu. Nie zapisuje całego HTML, haseł ani cookies. Program odłącza się od zewnętrznego Chrome bez zamykania jego istniejącego kontekstu.

Przed automatycznym użyciem procentu sprawdź nagłówki i zakres. Widoczność pierwszej tabeli nie gwarantuje zakończenia dowolnego asynchronicznego widoku. Przykład należy dostosować, jeśli układ strony się zmieni.

## 5. HTTP i parsowanie

Wiele stron można pobrać bez klikania, używając uwierzytelnionych żądań. [http-reference.md](http-reference.md) opisuje sesję, metody, parametry i format odpowiedzi.

```text
zalogowana sesja → lista/identyfikatory → strona/szczegół/plik
  → kontrola odpowiedzi → parser → rekordy + źródło + czas
```

HTML z serwera i DOM po wykonaniu JavaScriptu mogą się różnić. Oceny mają też szczegóły w `template`, a kalendarz — tablicę danych w skrypcie. Parsuj te dane bez wykonywania pobranego kodu.

## 6. Osobne przebiegi

Zapisuj nowe pobrania w nowych katalogach:

```text
private-export/runs/DATA-DZIAL/
  run.json
  records.json
  snapshots/
  files/
  coverage.json
```

Rekord przebiegu powinien zawierać: dział, konto/rok, żądany zakres, czas, wersję parsera, źródła, oczekiwane i pobrane identyfikatory oraz status kompletny/częściowy/nieudany. Provider może być opisany jako `browser-dom`, `playwright` albo `authenticated-http`. Identyfikator dowodu REA nie jest wymagany.

Oczyszczaj materiały źródłowe z sekretów i elementów wykonywalnych. Zachowuj potrzebne dane osobiste oraz datę i pochodzenie. Nie nadpisuj starszych przebiegów. Nie oznaczaj eksportu jako kompletnego przed sprawdzeniem paginacji i zakresu.

## 7. Poszczególne działy

[extraction-recipes.md](extraction-recipes.md) opisuje osobne pobieranie ocen, frekwencji, wiadomości, plików, zadań, kalendarza i pozostałych danych. Przepisy są niezależne od narzędzia HTTP/DOM.

- GET nie gwarantuje braku zmiany stanu: niektóre odnośniki usuwają lub zmieniają dane.
- POST nie zawsze zapisuje dane: szczegóły kalendarza używają POST do odczytu.
- Otwarcie wiadomości może oznaczyć ją jako przeczytaną; to osobna opcja zakresu.
- Zmiana selecta może wysłać formularz, a kliknięcie wiersza — pobrać plik.

## 8. Kontrola poprawności

1. Potwierdź konto, rolę, rok i okres.
2. Sprawdź status, końcowy URL i treść. HTTP 200 może oznaczać stronę logowania.
3. Porównaj odkryte i zapisane identyfikatory/zakresy.
4. Odróżnij pusty wynik od błędu pobrania.
5. Dla tygodni sprawdź zaznaczoną datę; dla plików rozmiar i hash.
6. Brak rekordu w niepełnym odczycie nie oznacza jego usunięcia.

Przy wygaśnięciu sesji lub 401/403 sprawdź normalne logowanie i zgodność żądania z UI. Nie zapisuj strony błędu jako danych i nie obchodź kontroli dostępu. Jeśli klient HTTP dostaje inną odpowiedź niż przeglądarka, użyj normalnego odczytu w przeglądarce.

## 9. Materiały historyczne

Skrypty w `analysis/` częściowo zależą od nazw plików i identyfikatora karty pierwszego eksportu. Nie są wymagane do opisanego odczytu bez REA. Konwerter `normalize_rea_capture.py` służy wyłącznie do formatu REA.

Poprzednie instrukcje zachowano osobno: [rea-runbook.md](rea-runbook.md) i [rea-extraction-notes.md](rea-extraction-notes.md). Projekt SQL nie zależy od narzędzia pobierania.

## Źródła

Dokumentacja Playwright 1.64.1: [connectOverCDP](https://github.com/microsoft/playwright/blob/v1.64.1/docs/src/api/class-browsertype.md), [lokatory](https://github.com/microsoft/playwright/blob/v1.64.1/docs/src/api/class-locator.md), [Browser.close](https://github.com/microsoft/playwright/blob/v1.64.1/docs/src/api/class-browser.md). Endpointy aplikacji opisano na podstawie obserwacji z 10 listopada 2026; nie stanowią oficjalnej umowy API.
