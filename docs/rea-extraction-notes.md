# Historyczne przepisy dla REA

Ten dokument zachowuje poprzednią wersję instrukcji. Główne, niezależne od REA przepisy są w [extraction-recipes.md](extraction-recipes.md).

# Pobieranie poszczególnych danych osobno

Każdy przepis zaczyna się od własnej zalogowanej sesji i aktualnego `target_id`. Przygotowanie katalogu, uruchomienie REA i konwersję wyników opisuje [runbook REA](rea-runbook.md). Nie trzeba wykonywać wszystkich przepisów w jednym przebiegu.

W adresach poniżej `ID_UCZNIA`, `ID_WIADOMOSCI`, `ID_ZADANIA` i identyfikatory plików oznaczają **wartości znalezione w aktualnym UI tego konta**. Nie są zakresami do odgadywania. Każdy zapis powinien mieć URL, zakres danych, datę obserwacji i informację o kompletności.

## 1. Jedna informacja: procent frekwencji

1. Otwórz `/dziennik/statystykafrekwencji` i zachowaj DOM.
2. Sprawdź zaznaczony zakres: cały rok albo wybrane daty.
3. Po konwersji otwórz `data/*.json` i znajdź tabelę zestawienia frekwencji.
4. Odczytaj wiersz `Podsumowanie`, grupę kolumn `Cały rok` i kolumnę `Frekwencja w %`. Dla pojedynczego przedmiotu wybierz jego wiersz.
5. Zachowaj również liczniki i nagłówki. Nie spłaszczaj danych tak, żeby pomylić sąsiednie grupy kolumn I/II okresu.
6. Zapisz `reported_percentage`, zakres dat/okres, przedmiot lub całość oraz datę pobrania.

Przykładowe pytanie „jaką mam frekwencję?” wymaga właśnie tego odczytu, a nie pobierania wiadomości czy całego planu lekcji. Nie licz procentu jako średniej procentów przedmiotów.

## 2. Szczegółowa frekwencja — jedna lekcja, tydzień albo rok

1. Otwórz `/dziennik/frekwencja`.
2. Odczytaj własnego ucznia z `select[name=uczen]` oraz dozwolone tygodnie z `select[name=data_poniedzialek]`.
3. Dla konkretnego tygodnia w badanym wdrożeniu działał odczyt:

   ```text
   /dziennik/frekwencja?data_poniedzialek=YYYY-MM-DD&uczen=ID_UCZNIA
   ```

4. W wyniku sprawdź, że **zaznaczona opcja tygodnia jest równa żądanej dacie**. Sam poprawny URL albo HTTP 200 nie wystarcza.
5. Odczytaj datę, numer/godziny lekcji, przedmiot i status obecności. Rozpoznawaj również legendę, klasy CSS, atrybuty `title` oraz oznaczenia graficzne, zamiast opierać się wyłącznie na kolorze.
6. Dla całego roku powtórz odczyt dla wszystkich aktualnych opcji tygodni. Pierwszy eksport miał 43 tygodnie; to nie jest stała aplikacji.
7. Zapisz zestaw oczekiwanych i poprawnie potwierdzonych tygodni. Przyszłe, puste lekcje nie są nieobecnościami.

`/dziennik/obecnosci` zawiera też przegląd i ukryte w DOM szczegóły rozwijanych wierszy `tr.podswietl`. W badaniu kliknięcie tylko rozwijało istniejący wiersz `.szczegoly_nieobecnosci`, bez nowego żądania. Można wyciągnąć te dane bez klikania.

`/mobile/frekwencja` daje dodatkowy układ i szablony szczegółów. Jego checkboxy i przycisk usprawiedliwiania **nie są filtrem odczytu** — nie aktywuj ich.

Jeśli GET przestanie obsługiwać filtr, sprawdź aktualny formularz. Nie zapisuj wielokrotnie domyślnego tygodnia jako rzekomo różnych tygodni.

## 3. Oceny: jedna, wszystkie i klasyfikacyjne

1. Otwórz `/dziennik/oceny` i odkryj odnośniki okresów.
2. Pobierz oferowane okresy, np. `/dziennik/oceny/?semestr=1` i `?semestr=2`. Nie zakładaj, że zawsze są dwa ani że drugi już zawiera wpisy.
3. Osobno zapisz `/dziennik/oceny/?koncowe=true`: oceny klasyfikacyjne nie są kolejnymi ocenami cząstkowymi.
4. Pobierz `/mobile/oceny`. W badanym układzie szczegółowe dane były już w elementach `template` w DOM.
5. Zbierz elementy `.page-marks-prt-subj-mrk[data-id]`. Ten sam identyfikator występuje także na skróconym kafelku `.page-marks-prt-mrk`; nie zapisuj go drugi raz jako innej oceny.
6. Przedmiot pochodzi z odpowiedniego nadrzędnego wiersza `tr.subject`. Podsumowanie jest przy ocenie, a pełne szczegóły w następnym wierszu `rowRolling`.
7. Zachowaj: identyfikator, przedmiot, okres, oryginalny zapis oceny, jawną wartość liczbową, wagę, wliczanie do średniej, opis, autora, datę wpisania i odniesienie do lekcji — o ile źródło je podaje.
8. `text-line-through` oznacz jako obserwowany status wycofania/przekreślenia. Nie usuwaj takiego rekordu z historii.

Dla jednej oceny wystarczy jej identyfikator znaleziony na bieżącej stronie i odpowiadający mu szablon. Nie trzeba otwierać panelu, jeżeli dane są już w DOM.

Wartość `4+` zachowaj jako tekst. Nie przypisuj jej samodzielnie wartości `4.5`, jeśli źródło tego nie mówi.

`/dziennik/wykresyocen` oraz wariant okresu zawierają dodatkowe serie wykresów. Zapisuj je jako dane pomocnicze; nie odtwarzaj z wykresu identyfikatorów pojedynczych ocen. W pierwszym eksporcie liczby pochodziły z literałów `d1.push`, `d2.push`, `d3.push`; parsuj wyłącznie liczby, nigdy nie wykonuj pobranego skryptu.

## 4. Wiadomości — osobno lista i treść

### Lista bez otwierania wiadomości

1. Otwórz `/dziennik/wiadomosci`.
2. Zachowaj aktualne filtry, sortowanie i stan widoku kosza.
3. Zbierz odnośniki z `.stronnicowanie` i przejdź po wszystkich stronach.
4. W tym wdrożeniu paginacja odebranych używała `odebrane=N`, a wysłanych `wyslane=N`. Parametr `strona` występował również w odnośnikach sortowania — nie traktuj każdego takiego linku jako kolejnej strony.
5. Zachowaj metadane widocznych wierszy: temat, nadawcę, daty, stan odczytu, liczbę załączników i identyfikator.
6. Odkryj foldery przez `/dziennik/folderywiadomosci`; jeżeli istnieją, wykonaj paginację osobno dla każdego folderu.
7. Listę wysłanych pobierz przez `/dziennik/wiadomosciwyslane`.

### Treść jednej lub wszystkich wiadomości

1. Potwierdź, że otwarcie i możliwe oznaczenie jako przeczytane jest objęte zakresem pracy.
2. Dla odebranych znajdź prefiks w `table[link]` i identyfikatory wierszy `tr.podswietl[rel]`.
3. Obserwowany widok treści odebranej: `/dziennik/wiadodebrana?id=ID_WIADOMOSCI`.
4. Dla wysłanych handler prowadził do `/dziennik/wiadwyslana/?id=ID_WIADOMOSCI`.
5. Zachowaj treść, temat, nadawcę, widocznych odbiorców, daty, informacje o odczycie oraz listę załączników.
6. Deduplikuj odkryte odczyty. Nie zakładaj bez dowodu, że taki sam numer w widoku odebranych i wysłanych identyfikuje tę samą encję.
7. Po pobraniu wszystkich szczegółów porównaj zbiory identyfikatorów z list i szczegółów. Liczba wykonanych żądań nie dowodzi kompletności.

Widok kosza otwieraj tylko poprzez aktualny odnośnik **wyświetlenia** kosza. W badanym UI występowało `pokazkosz=true/false`; nie myl tego z `kosz=...`, które służyło do zmiany stanu wiadomości. Po odczycie przywróć wcześniejszy widok.

Nie wywołuj wariantów `archiwizuj`, `skasuj`, `oznaczenieGwiazdka`, przenoszenia do kosza, przywracania, odpowiedzi, przekazywania ani wysyłki.

## 5. Załączniki i biblioteka plików

1. Zapisz dokładne odnośniki z pobranych rekordów. Obserwowane wzorce:

   ```text
   /dziennik/wiadodebrana/?id=...&zalacznik=...
   /dziennik/wiadwyslana/?id=...&zalacznik=...
   /dziennik/wyslijzadanie/?id_zadania=...&uczen=...&zalacznik=...
   ```

2. Dla biblioteki otwórz `/dziennik/bazaplikow`. W badanym UI kliknięcie `tr.podswietl[rel]` prowadziło do `/dziennik/bazaplikow/?pobierz=ID_PLIKU`.
3. Utwórz kolejkę deduplikowaną po rzeczywistym adresie. Nie wybieraj adresów tylko dlatego, że zawierają słowo „zalacznik” — link sortowania `liczba_zalacznikow` nie jest plikiem.
4. Skorzystaj z [szablonu odczytu pliku](examples/rea-attachment.json). Wpisz aktualny target i ścieżkę z kolejki; uruchom CLI do prywatnego pliku.
5. W `normalized_result.events.items` powiąż zdarzenie `request` i odpowiednie `network-content` przez `transaction_id`. Wybierz `phase=response` i właściwy URL, nie pierwszą dowolną odpowiedź z ładowania strony.
6. Wymagaj `body.state=captured`, poprawnego statusu i oczekiwanej treści. Odpowiedź HTML zamiast PDF może być stroną logowania albo błędem.
7. Gdy `encoding=base64`, zdekoduj `content` i sprawdź jednocześnie `bytes` i `sha256`.
8. Zachowaj nazwę z `Content-Disposition` jako metadane. Nazwa lokalna musi być pozbawiona separatorów ścieżek i niebezpiecznych znaków.
9. Nie wykonuj pobranych plików. Powiąż każdy z wiadomością, zadaniem lub biblioteką, z której pochodzi.

Minimalny przykład dekodowania **jednego** pliku z szablonu, po ustawieniu `RUN_DIR`:

```sh
python3 - "$RUN_DIR" <<'PY'
import base64, hashlib, json, sys
from pathlib import Path
from urllib.parse import urlsplit

root = Path(sys.argv[1])
payload = json.loads((root / 'raw-capture.json').read_text())
if 'ok' in payload and not payload['ok']:
    raise SystemExit('REA zgłosiło błąd; nie zapisano pliku')
evidence = payload.get('data', payload)
config = json.loads((root / 'input.json').read_text())
start = urlsplit(config['start_url']['url'])
wanted = start.scheme + '://' + start.netloc + config['actions'][0]['path']
events = evidence['normalized_result']['events']['items']
requests = {x['transaction_id']: x for x in events if x['kind'] == 'request'}
matches = [x for x in events if x['kind'] == 'network-content'
           and x['phase'] == 'response'
           and requests.get(x['transaction_id'], {}).get('url', {}).get('url') == wanted]
assert len(matches) == 1, 'Brak jednoznacznej odpowiedzi pliku'
item = matches[0]
body = item['body']
assert body['state'] == 'captured', body.get('reason')
assert body['encoding'] == 'base64'
assert 'text/html' not in body.get('media_type', '').lower(), 'Otrzymano HTML'
responses = [x for x in events if x['kind'] == 'response' and x['transaction_id'] == item['transaction_id']]
assert len(responses) == 1 and responses[0]['status'] == 200
data = base64.b64decode(body['content'], validate=True)
assert len(data) == body['bytes']
assert hashlib.sha256(data).hexdigest() == body['sha256']
output = root / 'attachment.bin'
with output.open('xb') as handle:
    output.chmod(0o600)
    handle.write(data)
manifest = {'url': wanted, 'file': output.name, 'bytes': len(data),
            'sha256': body['sha256'], 'media_type': body.get('media_type'),
            'evidence_id': evidence.get('evidence_id')}
(root / 'attachment.json').write_text(json.dumps(manifest, indent=2) + '\n')
print('Zapisano i sprawdzono', len(data), 'bajtów')
PY
```

Jeśli wystąpi przekierowanie, identyfikator końcowej transakcji trzeba powiązać przez łańcuch `redirected_from_transaction_id`. Nie wolno po prostu przypisać przypadkowej odpowiedzi do żądanego pliku. W pierwszym eksporcie użyte adresy plików nie wymagały takiego obejścia.

## 6. Zadania domowe i istniejące odpowiedzi

1. Otwórz `/dziennik/zadaniadomowe` i `/dziennik/zadaniadomowearchiwalne`.
2. Przejdź przez wszystkie aktualnie oferowane strony archiwum.
3. Odczytaj `id_zadania`, `uczen` i kontekst strony z wierszy `tr.podswietl`.
4. Obserwowany handler otwierał `/dziennik/wyslijzadanie/?id_zadania=...&uczen=...&o=...`, dla archiwum także z informacją `strona`.
5. Sam widok służy również do wysyłania, ale przy odczycie **nie wypełniaj i nie wysyłaj formularza**. Zapisz pełną treść polecenia, termin, przedmiot, autora, istniejące odpowiedzi, komentarze i widoczne statusy.
6. Pobierz jawnie dostępne załączniki osobną procedurą.
7. Wariant `zmien_status_zrobienia` zmienia dane — nie wywołuj go podczas odczytu.

Strony z edytorem powodowały w REA błąd walidacji DOM. Fallback `capture_editor_pages.mjs` używa `DOM.getDocument` i `DOM.getOuterHTML`; trzeba podmienić target, przygotować nową kolejkę i nowy katalog wyjściowy. Nie uruchamiaj go bez zmian na starych nazwach plików. Zapisz, że źródłem był bezpośredni CDP, zamiast nadawać mu zmyślony identyfikator dowodu REA.

Wyszukiwarka zadań to formularz GET do `/dziennik/wyszukiwarkazadan`, pole `f`. Wyniki zależą od zapytania; nie zastępują pełnego przejścia aktualnej listy i archiwum.

## 7. Sprawdziany i kartkówki

1. Otwórz `/dziennik/sprawdziany`.
2. Przejdź do `/dziennik/sprawdzianyarchiwalne` i podążaj za rzeczywistą paginacją; w badaniu używała `uczen` i `strona`.
3. Zachowaj rodzaj, datę/godziny, przedmiot, pełny opis, autora i dostępne daty wpisania.
4. Wyciągnij również treści tooltipów, legend i informacji o naruszeniu zasad.
5. Powiąż wpisy kalendarza ze sprawdzianami tylko po jawnym identyfikatorze źródłowym. Podobny tytuł i data nie gwarantują tożsamości.

## 8. Kalendarz: wydarzenia i pełne szczegóły

1. Pobierz `/dziennik/kalendarzklasowy` oraz `/dziennik/kalendarz`.
2. Zachowaj widoczne i ukryte szablony. **Przed usunięciem skryptów z surowego DOM** odczytaj literał `events: [...]`, jeżeli istnieje.
3. W badanym wdrożeniu tablica była poprawnym JSON. Parsuj ją parserem JSON z kontrolą końca tablicy; nigdy przez `eval` albo wykonanie pobranego JavaScriptu.
4. Zapisz oryginalny klucz, tytuł, pełny komentarz, początek/koniec i typ. Aktualnie wyświetlony miesiąc nie wyznacza zakresu danych całej tablicy.
5. Dla rekordów z niepustym kluczem handler UI pobierał szczegóły przez **POST** do `/dziennik/ajaxkalendarzklasowy`, z formularzowymi polami `typ`, `uczen`, `id` i nagłówkiem `X-Requested-With: XMLHttpRequest`.
6. W tym wdrożeniu GET z tymi parametrami zwracał pustą odpowiedź. Nie oznaczało to braku szczegółów. Przykład odczytu zgodnego z UI jest zapisany w `read_calendar_details.mjs`.
7. Nie przetwarzaj pozycji z pustym ID jako istniejącego rekordu szczegółowego. Są również syntetyczne wydarzenia, np. święta i granice okresów.
8. Osobno odnotuj wynik każdego odczytu: status, niepustą treść, hash i identyfikator wydarzenia.

`ajaxkalendarzklasowynowywpis`, formularze własnych wpisów, drukowanie i wysyłanie powiadomień są innymi operacjami. Nie wywołuj ich jako części odczytu szczegółów.

## 9. Plan lekcji i zastępstwa

1. Otwórz `/dziennik/planlekcji`. Może przekierować do `?typ=podstawowy`.
2. Odkryj dostępne typy z odnośników: w badaniu `podstawowy`, `pozalekcyjny`, `swietlicowy`.
3. Odczytaj wszystkie wartości z `select[name=tydzien]`, także gdy select znajduje się poza formularzem. Oryginalny DOM zachowuje je nawet wtedy, gdy prosty parser formularzy ich nie indeksuje.
4. Jeden tydzień pobierz przez `/dziennik/planlekcji?typ=TYP&tydzien=YYYY-MM-DD`.
5. Zweryfikuj zakres widocznego tygodnia i typ. Zachowaj przedmiot, godziny, nauczyciela, salę, odwołania oraz opisy tooltipów.
6. Dla pełnego zakresu pobierz iloczyn **dostępnych** typów i tygodni. Dla szybkiego pytania wystarczy wybrany typ i tydzień.
7. Osobno zapisz `/dziennik/zastepstwa`, `/dziennik/planzdziennikow` i `/dziennik/planzajec`, jeżeli są dostępne w UI.
8. Rozdziel lekcję planowaną od rzeczywistego zastępstwa/odwołania. Nie twórz dwóch lekcji tylko dlatego, że ta sama pozycja występuje w dwóch widokach.

Przełączniki widoczności mogą zmieniać preferencje sesji. Zachowaj ich poprzedni stan i przywróć go po zakończeniu, jeśli je zmieniałeś.

## 10. Zachowanie, komunikaty, oświadczenia i ankiety

| Dział | Obserwowane wejście | Co zachować |
| --- | --- | --- |
| Zachowanie | `/dziennik/zachowanie` | Treści wpisów, autor, czas, jawny typ/punkty/status |
| Komunikaty | `/dziennik/komunikaty` | Pełne treści i dostępne daty/autorów |
| Biblioteka | `/dziennik/biblioteka` | Dostępne informacje konta i odnośniki; nie zakładaj, że to biblioteka plików |
| Oświadczenia | `/dziennik/oswiadczenia` | Treść i istniejący status odpowiedzi; bez akceptowania |
| Ankiety | `/dziennik/ankiety`, `/mobile/ankiety` | Lista, dostępne treści i istniejące odpowiedzi; bez wysyłki |
| Powiadomienia | `/dziennik/powiadomienia` | Widoczne informacje i aktualne ustawienia; bez zmiany checkboxów i zapisu |

Dla każdego widoku sprawdź, czy istnieją odnośniki do szczegółów i paginacja. Nie interpretuj pustej listy jako braku całego modułu. Odróżnij przeczytanie treści od zaakceptowania oświadczenia lub wysłania ankiety.

## 11. Profil, urządzenia, historia i płatności

| Wejście | Zakres odczytu |
| --- | --- |
| `/dziennik/edytujprofil` | Aktualne jawne wartości profilu; nie naciskaj zapisu |
| `/dziennik/scalkontaemailem` | Lista/powiązania, jeśli są wyświetlane; bez łączenia kont |
| `/dziennik/mojeurzadzenia` | Dostępne metadane urządzeń; bez rejestracji i odwołania dostępu |
| `/dziennik/mojelogowania` | Widoczna historia logowań; uwzględnij paginację, jeśli jest |
| `/dziennik/zbiorki` | Dostępne należności/zbiórki |
| `/dziennik/wplaty` | Widoczne wpłaty, statusy i daty; bez zlecania płatności |
| `/dziennik/instrukcje` | Dostępne instrukcje i odnośniki |

Odczytuj wartości kontrolek formularza bez ich zmieniania. Nie zapisuj haseł, cookies, kluczy sesji ani sekretów konfiguracji 2FA. Nie otwieraj automatycznie workflow zmiany hasła, rejestracji urządzenia czy weryfikacji dwuetapowej w ramach eksportu danych.

`/dziennik/poprzednielata` można obejrzeć jako listę. Dalszy link `/helper/zalogujnakontoglobalne` zmienia kontekst uwierzytelnienia; w dotychczasowym eksporcie nie był aktywowany. Archiwalne lata wymagają osobno ustalonego zakresu i późniejszego potwierdzenia konta/roku, zamiast mieszania danych z bieżącym rokiem.

## 12. Odkrywanie kolejnych podstron

1. Zapisz `/dziennik/mapastrony` i `/mobile/mapastrony`.
2. Zbierz `href`, akcje formularzy i faktyczne handlery UI. Część wierszy ma adres w `rel`, `link` albo innych atrybutach, a nie w `href`.
3. Dla każdego kandydata zapisz źródło, metodę i parametry oraz klasyfikację: odczyt, zmiana stanu, nieznane.
4. Przechodź automatycznie tylko do rozpoznanych odczytów w dozwolonym kontekście. Zachowuj końcowy URL.
5. Traktuj desktop i mobile jako różne prezentacje, nie automatycznie różne dane. W badaniu niektóre mobilne ścieżki przekierowywały do `glowna` lub `frekwencja`.
6. Zapisuj powód pominięcia. Odnośnik widoczny w mapie strony nie dowodzi istnienia osobnego działającego widoku.
7. Po zmianie wyglądu strony najpierw ponownie potwierdź selektory i znaczenie kontrolek. Nie uruchamiaj starej listy kliknięć w ciemno.

## Kontrola końcowa każdego przepisu

- Czy konto, rok, przedmiot/okres i zakres są właściwe?
- Czy pobrano wszystkie odkryte strony/identyfikatory dla tego zakresu?
- Czy zachowano zera i braki jako różne stany?
- Czy duplikaty są powiązane po tożsamości źródłowej, a nie po podobnym tekście?
- Czy istnieją statusy niekompletnego pobrania i oryginalne źródła?
- Czy pliki zgadzają się rozmiarem i hashem?
- Czy zapis nie zawiera sekretów technicznych i znajduje się poza Git?

Liczba rekordów zależy od konta i daty. Weryfikuj ją na podstawie aktualnych list i paginacji, nie liczby wyników z wcześniejszego eksportu.
