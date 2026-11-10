# Dokumentacja mobiDziennika: dane, HTTP i projekt SQL

Dokumentacja opisuje odczyt danych przez zwykłą przeglądarkę, automatyzację lub uwierzytelnione HTTP. **Nie wymaga REA.** Ścieżki aplikacji pochodzą z obserwacji z 10 listopada 2026. Nie są oficjalną specyfikacją producenta. Nie utworzono bazy SQL ani migracji.

1. [Pobranie jednej informacji lub nowego przebiegu](scraping-runbook.md).
2. [Sesja, endpointy, metody i przykłady HTTP](http-reference.md).
3. [Osobne przepisy: oceny, frekwencja, wiadomości, pliki, zadania i pozostałe działy](extraction-recipes.md).
4. [Projekt relacyjnej bazy SQL](sql-design.md).
5. [Przykład odczytu frekwencji w Playwright](examples/read-attendance.mjs).

Raporty i rzeczywiste eksporty konta znajdują się wyłącznie lokalnie w `analysis/` i `private-export/`. Są ignorowane przez Git i nie należą do publikowanej dokumentacji.

## Materiały historyczne

- [Poprzedni przepływ REA](rea-runbook.md).
- [Zachowana poprzednia wersja przepisów](rea-extraction-notes.md).
- Opcjonalne szablony narzędzia: [strona](examples/rea-page.json), [nawigacja](examples/rea-navigation.json), [załącznik](examples/rea-attachment.json).

Te materiały zachowano dla odtwarzalności pierwszej analizy. Nie są wymagane do głównej instrukcji. Repozytorium nadal nie zawiera kompletnego programu do automatycznego pobierania wszystkich działów.
