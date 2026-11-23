# Wspólne modele domenowe

Modele znajdują się w `mobidziennik/models/`. Są kontraktami danych Python/JSON,
nie tabelami SQL ani obietnicą dostępności pól. Podstawa: `sql-design.md` oraz
`extraction-recipes.md`. Tylko `Grade` i `GradesResponse` są obecnie zasilane
parserem. Pozostałe kontrakty są propozycją do weryfikacji podczas implementacji
kolektorów. Nie tworzą API, synchronizacji ani obsługi zapisu.

| Moduł | Zakres |
| --- | --- |
| common | identyfikacja, zakresy, terminy, metadane i typowana kolekcja |
| school | szkoła, konto, osoby, rok, okres, przedmiot, klasa i kurs |
| grades | oceny cząstkowe i klasyfikacyjne |
| schedule | lekcje, wpisy planu i zastępstwa |
| attendance | statusy, pojedyncze obecności, liczniki i raportowana frekwencja |
| messages | wiadomości, odbiorcy, skrzynki, foldery i załączniki |
| work | zadania, wykonanie per uczeń, odpowiedzi, sprawdziany, kalendarz |
| other | zachowanie, ogłoszenia, deklaracje, ankiety, płatności, urządzenia, logowania, biblioteka i instrukcje |

## Reguły

- `SourceRef` łączy origin, namespace, scope_key i source_key. Sam numer nie
  identyfikuje globalnie rekordu. Tożsamości złożone i wywnioskowane są oznaczane.
- `source_ref=None` oznacza nieustaloną tożsamość, nie pozwala łączyć rekordów po nazwie.
- `NamedRef` zachowuje nazwę nawet bez potwierdzonego ID osoby/przedmiotu.
- `None` oznacza brak wiedzy, `[]` potwierdzoną pustą listę. Flagi nie mają
  domyślnego `False`, jeśli źródło ich nie dostarczyło.
- `status_raw` i `kind_raw` zachowują oryginalne oznaczenia. Nieznany status
  normalizowany pozostaje `unknown`; parser nie może zgadywać semantyki.
- `Period` rozróżnia `all_day` (daty; koniec włącznie) oraz `timed`
  (momenty ze strefą; koniec opcjonalny). Adapter konwertuje semantykę źródła.
- `Decimal` zachowuje dokładność, a JSON zapisuje go jako tekst. Nie dopisujemy
  reguł liczenia średnich ani frekwencji.
- `Message` nie ma globalnej flagi odczytu; stan należy do `MailboxItem` i do wiersza listy `MessageSummary` (bez treści)
  lub `MessageRecipient`. Nie pobierano treści: `body_text=None`.
- Załącznik zawiera metadane, nie bajty ani adres z tokenem. Sama obecność
  modelu nie oznacza pobrania pliku.
- `Collection[T]` wymaga metadanych i waliduje typ elementów. Kompletność
  domyślnie jest nieznana, a nie pełna. Czas obserwacji nie jest czasem zmiany.
- `GradesResponse` pozostaje zgodnym kontraktem istniejącego CLI; migracja
  do wspólnego `Collection[Grade]` wymaga osobnej decyzji o zmianie JSON.
- Nie modelujemy teraz magazynu sekretów, wszystkich tabel audytu ani dostaw
  webhooków. To kontrakty infrastruktury, nie dane odczytywane z dziennika.

Przykład konsumenta:

```python
from mobidziennik.models import Collection, Message

result = Collection[Message].model_validate(payload)
for message in result.items:
    print(message.subject)
```

Walidacja oparta na Pydantic 2.14.3; dokumentacja API sprawdzona przez Context7
w [wersji 2.14.1](https://github.com/pydantic/pydantic/blob/v2.14.1/docs/concepts/models.md).
