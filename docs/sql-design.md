# Projekt jednej relacyjnej bazy SQL

**To projekt logiczny. Nie utworzono bazy, migracji ani tabel.** Model nie zakłada jeszcze konkretnego silnika. Przed implementacją trzeba wybrać środowisko, sposób przechowywania dat/JSON/binariów oraz wymagania dotyczące równoczesnego dostępu.

Model jest niezależny od REA. Dane mogą pochodzić z odczytu HTTP, DOM przeglądarki, Playwright lub innego kolektora; zapisujemy ich pochodzenie i czas bez wymagania specjalnego formatu narzędzia.

Cel: przechować wszystkie dostępne dane konta, ich powiązania, kolejne obserwowane wersje, pliki i pochodzenie danych. Przy tym umożliwić proste pytania o aktualne oceny, frekwencję, wiadomości czy kalendarz.

## Konwencje

- `id` oznacza wewnętrzny klucz główny. Konkretna reprezentacja, np. liczba lub UUID, pozostaje decyzją implementacyjną.
- `*_id` to klucz obcy do wskazanej tabeli; wyjątki, takie jak identyfikator dostawcy, mają nazwę `source_key` i typ tekstowy.
- Fakty nieznane mają `NULL`, a nie zmyślone zero, pustą datę czy wartość wywnioskowaną z nazwiska.
- Kwoty i wartości wymagające dokładności mają typ dziesiętny, nie zmiennoprzecinkowy.
- Zdarzenia czasowe zachowują moment w UTC, oryginalny zapis oraz znaną strefę źródła. Nie myl daty lekcji z czasem pobrania.
- Daty bez godziny, np. święto szkolne, pozostają datami; nie zamieniaj ich bez potrzeby na północ UTC.
- Każda encja domenowa ma wpis w `entities`. Pozwala to powiązać tożsamości źródłowe, wersje i obserwacje z prawdziwym kluczem obcym zamiast pary `nazwa_tabeli + dowolne_id`.
- W tabelach domenowych `id` jest również FK do `entities.id`; zgodność typu encji z tabelą musi być wymuszona w implementacji. `source_records` może mapować kilka potwierdzonych reprezentacji na tę samą encję.

## 1. Szkoła, konta i osoby

| Tabela | Główne pola | Relacje/uwagi |
| --- | --- | --- |
| `source_systems` | `id`, provider, `base_origin`, konfiguracja parsera, wersja konektora | Wdrożenie/źródło danych; bez sekretów sesji |
| `schools` | `id`, nazwa, adres, strefa czasowa | Kontekst organizacyjny |
| `school_sources` | `school_id`, `source_system_id`, `source_key` | Powiązanie szkoły z konkretnym wdrożeniem |
| `accounts` | `id`, `school_id`, typ/rola widoczna w źródle, status | Konto uwierzytelnione; bez hasła, cookies i tokenów |
| `people` | `id`, `school_id`, imię, nazwisko, dostępna nazwa wyświetlana | Uczeń, nauczyciel, opiekun i inny uczestnik |
| `person_contacts` | `id`, `person_id`, rodzaj, wartość, status weryfikacji, zakres widoczności | Kontakt tylko wtedy, gdy był dostępny |
| `account_people` | `account_id`, `person_id`, rodzaj powiązania | Nie zakładaj relacji jeden-do-jednego |
| `account_profiles` | `account_id`, login źródłowy, jawne ustawienia profilu | Oddziel profil od danych ucznia; bez sekretów logowania |
| `account_links` | `id`, `account_id`, `linked_account_id` albo jawny opis źródłowy, stan | Tylko widoczne istniejące powiązania |
| `school_years` | `id`, `school_id`, etykieta, data początku/końca | Np. rok szkolny 2026/2027 |
| `terms` | `id`, `school_year_id`, nazwa, kolejność, daty | Okresy są danymi, nie stałą „zawsze dwa” |
| `classes` | `id`, `school_year_id`, nazwa, `homeroom_teacher_id` | Klasa w konkretnym roku |
| `enrollments` | `id`, `student_id`, `class_id`, od/do, status | Uczeń może zmienić klasę |
| `subjects` | `id`, `school_id`, nazwa, kod | Słownik przedmiotów |
| `courses` | `id`, `class_id`, `subject_id`, rodzaj dziennika, grupa | Konkretny przedmiot/grupa w roku szkolnym |
| `course_students` | `course_id`, `enrollment_id`, od/do | Grupy i zajęcia dodatkowe nie zawsze obejmują całą klasę |
| `course_teachers` | `course_id`, `teacher_id`, od/do, rola | Wielu prowadzących i zmiany w czasie |

Osób nie łączymy globalnie po samym imieniu i nazwisku. Jeśli widok podaje wyłącznie tekst autora, zachowujemy `author_name_raw`, a `author_id` może pozostać pusty do potwierdzenia tożsamości. Podobnie rola konta i typ osoby nie są tym samym: opiekun może widzieć dane kilku uczniów.

## 2. Oceny

| Tabela | Główne pola |
| --- | --- |
| `grade_categories` | `id`, `course_id`, nazwa, domyślna waga, opis |
| `grades` | `id`, `enrollment_id`, `course_id`, `term_id`, `category_id`, `author_id`, `lesson_instance_id`, `assessment_id`, `display_value`, `numeric_value`, `weight`, `counts_toward_average`, opis, `entered_at`, `source_updated_at`, `is_struck_through`, `status_raw` |
| `classification_grades` | `id`, `enrollment_id`, `course_id`, `term_id`, rodzaj: przewidywana/śródroczna/roczna/inny, `display_value`, `numeric_value`, autor, data |
| `grade_chart_series` | `id`, zakres, uczeń/przedmiot/okres, etykieta serii, kolejność |
| `grade_chart_points` | `series_id`, kolejność punktu, współrzędne/wartość, etykieta źródłowa |

Zapis `4+` i jawna wartość liczbowa to różne pola. `numeric_value` pozostaje `NULL`, jeśli system go nie podaje. To samo dotyczy wagi i reguły wliczania do średniej.

Przekreślenie jest obserwacją wyglądu/statusu. Nie przypisujemy automatycznie czasu usunięcia ani nie kasujemy historii takiej oceny. Ocena klasyfikacyjna nie jest kolejną oceną cząstkową. Serie wykresów przechowujemy pomocniczo, a nie jako zastępstwo rekordów ocen.

## 3. Lekcje, plan i frekwencja

| Tabela | Główne pola |
| --- | --- |
| `timetable_entries` | `id`, `course_id`, typ planu, dzień tygodnia/data, godziny, numer lekcji, sala, nauczyciel, zakres obowiązywania, tydzień odniesienia, opis źródłowy |
| `lesson_instances` | `id`, `course_id`, `class_id`, data, numer, początek/koniec, temat, sala, nauczyciel, status: planowana/odbyta/odwołana/nieznany |
| `substitutions` | `id`, `lesson_instance_id`, poprzedni/nowy nauczyciel, poprzednia/nowa sala, rodzaj zmiany, opis |
| `attendance_statuses` | `id`, `source_system_id`, kod źródłowy, etykieta, znormalizowany rodzaj, zasady lokalnych obliczeń o ile potwierdzone |
| `attendance_records` | `id`, `enrollment_id`, `lesson_instance_id`, `attendance_status_id`, `status_raw`, spóźnienie w minutach jeśli jawne, komentarz, autor, czas wpisania |
| `attendance_summaries` | `id`, `enrollment_id`, `course_id` opcjonalne, `term_id` opcjonalne, zakres od/do, etykieta zakresu, `reported_percentage`, źródłowy mianownik jeśli podany, czas raportu |
| `attendance_summary_counts` | `summary_id`, `attendance_status_id`, liczba/jednostka, oryginalna etykieta |
| `attendance_calculations` | `id`, zakres, wersja reguł, data obliczenia, wynik, użyty mianownik, kompletność wejścia |

Powiązania:

```text
uczeń → zapis do klasy → attendance_records → konkretna lekcja → przedmiot
                                            ↑
                                plan / zastępstwo / odwołanie
```

Jedna lekcja pokazana w planie podstawowym i planie zbiorczym nie może automatycznie tworzyć dwóch lekcji. Jeśli źródło nie ma stabilnego ID, klucz z daty, numeru, dziennika i grupy wymaga jawnego oznaczenia jako klucz złożony/wywnioskowany oraz kontroli kolizji.

### Procent raportowany a obliczony

`attendance_summaries.reported_percentage` zachowuje wynik wyświetlany przez dziennik wraz z właściwym zakresem. `attendance_calculations` zawiera ewentualne własne obliczenie.

Nie zakładamy, jak producent liczy zwolnienia i spóźnienia. Nie liczymy frekwencji całości jako średniej procentów z przedmiotów. Brak wpisu na przyszłą lekcję nie oznacza nieobecności. Zerowy mianownik i niepełne dane są odrębnymi stanami.

## 4. Wiadomości i skrzynki

| Tabela | Główne pola |
| --- | --- |
| `messages` | `id`, `school_id`, temat, `body_html_sanitized`, `body_text`, `sender_person_id`, `sender_name_raw`, czas wysłania, ewentualne potwierdzone powiązanie wątku |
| `message_recipients` | `id`, `message_id`, `person_id` opcjonalne, nazwa źródłowa, rodzaj odbiorcy, dostarczono/odczytano jeśli dostępne |
| `message_folders` | `id`, `account_id`, nazwa, `parent_id`, rodzaj systemowy/własny |
| `mailbox_items` | `id`, `account_id`, `message_id`, `folder_id`, kierunek, otrzymano, `is_read`, `read_at`, gwiazdka, stan kosza/archiwum, oryginalny status |

Odczytanie wiadomości jest stanem konkretnej skrzynki/odbiorcy. Nie zapisujemy jednej globalnej flagi przeczytania w `messages`.

Nie łączymy automatycznie rekordów z odebranych i wysłanych tylko dlatego, że ich numery są jednakowe. Nie łączymy wątków po samym prefiksie „Re:” ani treści tematu. Różne prezentacje tej samej, potwierdzonej wiadomości mogą wskazywać jedną encję przez `source_records`.

Otwieranie wiadomości podczas kolekcji może zmienić stan w źródle. Zapis przebiegu musi odnotować, czy taki odczyt był dozwolony. Pierwsza lista nieprzeczytanych i późniejszy szczegół mogą opisywać dwa różne momenty — nie jest to atomowy snapshot.

## 5. Zadania, sprawdziany i kalendarz

| Tabela | Główne pola |
| --- | --- |
| `assignments` | `id`, `course_id`, autor, tytuł, pełna treść, zadano, termin, jawny status |
| `assignment_students` | `assignment_id`, `enrollment_id`, dostępny status wykonania/odpowiedzi, daty źródłowe |
| `submissions` | `id`, `assignment_id`, `enrollment_id`, autor odpowiedzi, treść, czas wysłania, komentarz/feedback, status |
| `assessments` | `id`, `course_id`, typ: sprawdzian/kartkówka/inny, termin, pełny opis, autor, czas zapowiedzi |
| `calendar_events` | `id`, `school_id`, tytuł, pełny opis, rodzaj, początek/koniec, `all_day`, autor, status, `assessment_id` lub `assignment_id` jeśli potwierdzone |
| `calendar_event_students` | `event_id`, `enrollment_id` |
| `calendar_event_classes` | `event_id`, `class_id` |

Treść zadania jest wspólna, ale wykonanie i odpowiedź są przypisane do ucznia. Odpowiedzi opiekuna i ucznia nie muszą mieć tego samego autora. Przechowujemy istniejące dane, bez wykonywania wysyłki.

Sprawdzian pokazany w kalendarzu powinien wskazywać istniejący `assessments.id`, jeśli źródło potwierdza tożsamość. Sam tytuł i data nie wystarczają. Wydarzenia syntetyczne, np. święto bez ID, trzeba odróżnić od natywnych rekordów źródła.

Pola `assessment_id`/`assignment_id` pozostają puste dla zwykłego wydarzenia. Implementacja powinna zabronić sprzecznych powiązań i zachować oryginalny typ zdarzenia.

## 6. Pozostałe informacje

| Tabela | Główne pola |
| --- | --- |
| `behavior_entries` | `id`, `enrollment_id`, rodzaj źródłowy, treść, punkty jeśli jawne, autor, data, status |
| `announcements` | `id`, szkoła/zakres, tytuł, treść, autor, daty publikacji/obowiązywania |
| `announcement_recipients` | Ogłoszenie, konto/osoba/klasa jeśli jawnie podane, widoczny stan odczytu |
| `notifications` | `id`, `account_id`, typ, treść, termin/utworzono, odczytano, potwierdzone odniesienie do encji |
| `declarations` | `id`, tytuł, treść, wersja dokumentu, obowiązywanie, autor |
| `declaration_responses` | Deklaracja, konto/osoba, istniejąca odpowiedź i jej czas |
| `surveys` | `id`, tytuł, opis, dostępność, termin |
| `survey_questions` | `id`, `survey_id`, kolejność, treść, typ, wymagane |
| `survey_options` | `id`, `question_id`, kolejność, etykieta |
| `survey_responses` | `id`, `survey_id`, konto/osoba jeśli jawne, status, czas |
| `survey_answers` | `response_id`, `question_id`, odpowiedź tekstowa/liczbowa/innego jawnego typu |
| `survey_selected_options` | `answer_id`, `option_id` |
| `payment_requests` | `id`, uczeń/konto, tytuł, kwota, waluta, termin, status, organizator |
| `payments` | `id`, `payment_request_id`, kwota, waluta, data, status, jawna referencja |
| `login_events` | `id`, `account_id`, czas, widoczny adres IP, urządzenie/opis, wynik jeśli dostępny |
| `devices` | `id`, `account_id`, nazwa, rodzaj, rejestracja/ostatnia aktywność, jawny status |
| `account_preferences` | `account_id`, klucz, znormalizowana jawna wartość, wartość źródłowa |
| `instruction_documents` | `id`, tytuł, treść/odnośnik źródłowy, wersja, dostępny zakres |
| `library_records` | `id`, konto/osoba, jawny typ pozycji, tytuł, terminy, status, opis źródłowy |

Są to docelowe miejsca na dane, jeśli dany moduł je udostępnia. Pusta tabela nie oznacza, że przeprowadzono pełny odczyt działu. Nie tworzymy fikcyjnych odpowiedzi ankietowych ani statusów płatności. Biblioteka szkolna i biblioteka plików są różnymi modułami.

Wartości preferencji mogą być różnorodne, dlatego uzasadnione jest małe pole rozszerzeń. Nie zastępuje to osobnych tabel ocen, frekwencji, wiadomości czy wpłat.

## 7. Pliki w tej samej bazie

| Tabela | Główne pola |
| --- | --- |
| `file_contents` | `sha256` PK, rozmiar, zawartość binarna |
| `files` | `id`, `content_sha256` FK, oryginalna nazwa, deklarowany MIME, wykryty MIME opcjonalnie, rozmiar źródłowy, status pobrania, opis |
| `message_attachments` | `message_id`, `file_id`, kolejność |
| `assignment_attachments` | `assignment_id`, `file_id`, rodzaj |
| `submission_attachments` | `submission_id`, `file_id`, kolejność |
| `event_attachments` | `event_id`, `file_id` |
| `library_files` | `id`, konto/szkoła, `file_id`, nazwa/opis katalogowy |

Jeśli wszystko ma znajdować się fizycznie w jednej bazie, `file_contents` zawiera binaria. Dwa dokumenty o różnych nazwach mogą wskazywać ten sam hash zawartości, bez utraty nazw i relacji. Nazwa pliku nie jest jego kluczem.

Warunki przyjęcia treści: poprawny odczyt, oczekiwany rodzaj odpowiedzi, zgodny rozmiar i hash. Nie zapisujemy HTML strony logowania jako rzekomego PDF. Nie wykonujemy plików podczas importu.

## 8. Pochodzenie danych i historia

| Tabela | Główne pola | Cel |
| --- | --- | --- |
| `entities` | `id`, typ, `school_id`, utworzono lokalnie, aktualna wersja | Stabilny lokalny obiekt domenowy |
| `source_records` | `id`, `entity_id`, `source_system_id`, namespace/typ źródłowy, `scope_key`, `source_key`, rodzaj tożsamości natywna/złożona/wywnioskowana | Mapowanie źródła na encję |
| `collection_runs` | `id`, konto, rozpoczęto/zakończono, wersja konektora/parsera, tryb, zgoda na odczyt wiadomości, stan | Przebieg kolekcji |
| `collection_scopes` | `id`, `run_id`, dział, rok/okres/uczeń/filtr, planowane i ukończone odczyty, stan paginacji, kompletność | Dokładny zakres pojedynczego działu |
| `collection_requests` | `id`, `scope_id`, metoda, oczyszczony URL, jawne parametry, status, początek/koniec, rezultat | Żądanie i wynik bez sekretów |
| `source_snapshots` | `id`, `request_id`, provider, `evidence_id` opcjonalne, typ DOM/odpowiedź/JSON, oczyszczona treść lub blob, hash oryginału jeśli dostępny, hash zapisu, ograniczenia | Zachowany materiał do ponownego parsowania |
| `record_versions` | `id`, `entity_id`, numer wersji, kanoniczny hash danych, kanoniczna reprezentacja wersji, źródłowe czasy jeśli znane, zaobserwowano pierwszy/ostatni raz | Historia danych |
| `record_observations` | `id`, `version_id`, `snapshot_id`, `source_record_id`, czas, pozycja/selektor/pointer, rodzaj obserwowane/wywnioskowane, wersja parsera | Dowód pochodzenia konkretnej wersji |
| `collection_errors` | `id`, `run_id`/`scope_id`/`request_id`, kod, opis, zakres braków, status rozwiązania | Braki i diagnostyka |
| `integrity_checks` | `id`, rodzaj obiektu, FK do snapshotu/pliku/przebiegu, algorytm, oczekiwany/faktyczny wynik, czas | Weryfikacja eksportu |

Wersja kanoniczna może być serializowanym JSON-em, bo reprezentuje audyt historycznej wersji. Aktualne dane biznesowe nadal są w typowanych tabelach domenowych. Nie przechowujemy całego świata wyłącznie jako jednego pola JSON.

Źródłowe ID zachowujemy jako tekst. Klucz unikalności powinien obejmować:

```text
source_system_id + namespace + scope_key + source_key
```

`scope_key` jawnie koduje potrzebny kontekst, np. konto i rok, jeśli bez niego ID nie jest globalnie jednoznaczne. Brakujący zakres nie powinien przypadkiem omijać unikalności przez `NULL`; implementacja wymaga niepustej/znormalizowanej reprezentacji zakresu. Nie przenosimy identyfikatorów między rolami i latami na podstawie samej liczby.

Widok desktopowy i mobilny mapujemy na tę samą encję dopiero po potwierdzeniu tożsamości. Dodatkowe dane z jednego widoku nie mogą zostać skasowane przez uboższy widok z brakującymi polami.

## 9. Kolejne pobrania i aktualizacja

1. Utwórz `collection_runs` i wymagane zakresy.
2. Zapisz zaplanowane strony/identyfikatory i rzeczywiste wyniki żądań.
3. Zachowaj oczyszczone snapshoty przed parsowaniem.
4. Parsuj do modelu kanonicznego, bez dopisywania nieznanych faktów.
5. Znajdź `source_records` po pełnym kluczu źródłowym.
6. Dla nowej tożsamości utwórz encję; dla istniejącej porównaj hash **istotnych danych**, nie całego dynamicznego DOM.
7. Nowa treść tworzy nową wersję. Ta sama treść tworzy kolejną obserwację istniejącej wersji.
8. Aktualizuj stan bieżący z zachowaniem pochodzenia i wersji.
9. Oznacz kompletność każdego zakresu dopiero po sprawdzeniu paginacji, żądanych tygodni/okresów i wymaganych szczegółów.
10. Zakończ przebieg jako kompletny, częściowy lub nieudany.

`first_observed_at`/`last_observed_at` opisują czas obserwacji. Nie oznaczają faktycznego momentu zmiany w systemie źródłowym. Ten zapisujemy osobno wyłącznie wtedy, gdy został udostępniony.

### Brak rekordu nie jest usunięciem

Nieobecność na jednej stronie, w jednym folderze lub niepełnym pobraniu nie oznacza usunięcia. Wiadomość mogła trafić do innego folderu, a plan do innego tygodnia. Co najwyżej zapisujemy brak w określonym, sprawdzonym zakresie. Usunięcie/wycofanie jest osobnym faktem źródłowym, z podstawą jego stwierdzenia.

## 10. Klucze, spójność i indeksy

Najważniejsze reguły:

- FK dla relacji biznesowych; jawne tabele pośrednie dla relacji wiele-do-wielu.
- Unikalność pełnej tożsamości w `source_records`.
- Unikalność pary `entity_id + numer_wersji` oraz `file_contents.sha256`.
- Unikalność powiązań odbiorców/plików dopasowana do źródła, bez zgadywania po nazwie.
- Zakazy sprzecznych powiązań wydarzeń oraz walidacja zakresów dat i liczników.
- Wartości niezgodne z oczekiwaniami zachowujemy w materiale źródłowym i oznaczamy błędem parsowania; nie gubimy całego rekordu bez śladu.
- Dla danych historycznych preferowany `RESTRICT` przy usuwaniu rodziców; `CASCADE` tylko dla świadomie usuwanych, zależnych danych technicznych lub jawnie zaplanowanej retencji.

Indeksy wynikające z pytań użytkownika:

| Obszar | Indeks logiczny |
| --- | --- |
| Oceny | `enrollment_id, term_id, course_id, entered_at` |
| Lekcje | `course_id, date, lesson_number`; dodatkowo klasa i data |
| Obecności | `enrollment_id, lesson_instance_id` |
| Podsumowania | uczeń, zakres/okres, przedmiot, czas obserwacji |
| Skrzynka | `account_id, folder_id, received_at`; osobno stan odczytu |
| Zadania | uczeń/przedmiot i termin przez właściwe relacje |
| Kalendarz | zakres początku/końca oraz powiązania uczniów/klas |
| Historia | `entity_id, first_observed_at`; hash wersji |
| Kolekcja | konto, rozpoczęcie; zakres i stan; request/snapshot |

Wyszukiwanie pełnotekstowe wiadomości, zadań i ogłoszeń dodajemy po wyborze silnika. Nie zastępuje ono indeksów do zwykłych filtrów. Indeksów nie tworzymy na każdej kolumnie bez rzeczywistych zapytań.

## 11. Wygodne widoki odczytowe

Proponowane kontrakty widoków, bez tworzenia ich teraz:

| Widok | Odpowiada na pytanie |
| --- | --- |
| `v_student_grades` | Jakie oceny ma uczeń z przedmiotu i okresu, wraz z wagami i statusem? |
| `v_student_reported_attendance` | Jaką frekwencję raportuje dziennik dla konkretnego zakresu i kiedy ją pobrano? |
| `v_student_lesson_attendance` | Jaki był status ucznia na konkretnej lekcji? |
| `v_student_weekly_timetable` | Jaki jest plan wraz z zastępstwami i odwołaniami? |
| `v_account_inbox` | Jakie wiadomości są w skrzynce i jaki jest ich stan dla tego konta? |
| `v_student_assignments` | Jakie zadania, terminy i istniejące odpowiedzi są dostępne? |
| `v_student_calendar` | Jakie wydarzenia dotyczą ucznia, bez dublowania sprawdzianów? |
| `v_collection_coverage` | Co faktycznie pobrano, a czego brakuje? |

Przykładowe przyszłe zapytanie do raportowanej frekwencji:

```sql
SELECT reported_percentage, range_start, range_end, observed_at
FROM v_student_reported_attendance
WHERE enrollment_id = :enrollment_id
  AND scope_kind = :scope_kind
ORDER BY observed_at DESC;
```

Widok powinien rozróżniać raporty całoroczne, semestralne, zakresy dat i przedmioty. „Najnowszy wynik” bez tych filtrów może być najnowszym wynikiem innego zakresu.

## 12. Prywatność i odtwarzalność

- Nie importujemy haseł, cookies, tokenów sesji ani sekretów 2FA.
- Dane osób, wiadomości, logowań i urządzeń wymagają odpowiedniej kontroli dostępu i polityki retencji.
- Treści HTML są danymi. Przy wyświetlaniu wymagają oczyszczenia lub escapowania, nigdy bezpośredniego wykonania.
- Dane plików mogą być w tej samej bazie, ale ich kopia zapasowa i integralność muszą obejmować również binaria.
- Wersję parsera przechowujemy przy obserwacji. Zmiana parsera może zmienić interpretację bez zmiany źródła.
- Czysty materiał źródłowy pozwala ponownie sparsować dane bez ponownego otwierania wiadomości i zmieniania ich stanu.
- Ukończenie importu SQL nie oznacza kompletnego odczytu źródła; kompletność wynika z `collection_scopes` i dowodów pobrania.

## 13. Proponowana kolejność przyszłej implementacji

1. Kontekst szkoły, konta, roku i ucznia oraz identyfikacja źródeł.
2. Przebiegi, zakresy, żądania i snapshoty.
3. Oceny oraz frekwencja, razem z testami zgodności z UI.
4. Wiadomości, skrzynki i pliki z deduplikacją zawartości.
5. Zadania, odpowiedzi, sprawdziany i kalendarz z powiązaniami.
6. Pozostałe działy dostępne w danym koncie.
7. Wersjonowanie, aktualizacje przyrostowe i raport braków.
8. Widoki odczytowe i dopiero potem ewentualny interfejs/MCP.

Ten projekt zachowuje całość informacji z obecnego eksportu, a jednocześnie nie zakłada istnienia danych, których konto ani interfejs nie udostępniły.
