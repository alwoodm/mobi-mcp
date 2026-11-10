# Odczyt przez przeglądarkę i HTTP

## Zakres

Baza adresów: `https://school.example`.

Poniższe ścieżki i parametry zaobserwowano 10 listopada 2026 w kontekście zalogowanego ucznia. **To opis nieoficjalnego interfejsu webowego, nie publiczne REST API.** Metody, uprawnienia i struktura stron mogą się zmienić.

REA nie jest częścią tego interfejsu. Dowolny poprawnie uwierzytelniony klient może wykonać odpowiednie odczyty, jeśli wdrożenie akceptuje jego żądania. Dostęp do publicznego formularza logowania nie daje dostępu do prywatnych danych.

## Sesja i format

- Normalne logowanie ustanawia sesję przeglądarki. Nie zgaduj nazw cookies i nie przechowuj ich w kodzie.
- `fetch` uruchomiony we własnej stronie szkoły może użyć jej sesji przez `credentials: 'same-origin'`.
- `context.request` w Playwright współdzieli cookies z odpowiadającym kontekstem przeglądarki i może je aktualizować na podstawie `Set-Cookie`. Nie jest identyczny z transportem sieciowym Chrome.
- Osobne `fetch` w Node.js lub klient HTTP nie dziedziczą sesji Chrome. Wymagają własnej obsługi uwierzytelnienia; nie podajemy tu automatyzacji loginu, MFA ani obchodzenia kontroli dostępu.
- Większość odpowiedzi to HTML, nie JSON. Nie wywołuj `response.json()` bez sprawdzenia rzeczywistego formatu.
- Dla POST sprawdź encoding. `application/x-www-form-urlencoded` i JSON nie są zamienne.
- W razie wymagania tokenu formularza pobierz go z aktualnej strony i użyj wyłącznie w właściwym żądaniu; nie zapisuj go do bazy danych biznesowych.

## Mapa odczytów

| Dane | Metoda | Ścieżka | Parametry/uwagi |
| --- | --- | --- | --- |
| Mapa strony | GET | `/dziennik/mapastrony`, `/mobile/mapastrony` | Punkt odkrywania linków |
| Oceny cząstkowe | GET | `/dziennik/oceny/` | `semestr`, jeśli oferowany przez UI |
| Oceny klasyfikacyjne | GET | `/dziennik/oceny/` | `koncowe=true` |
| Szczegółowe szablony ocen | GET | `/mobile/oceny` | Dane również w `template` |
| Wykresy ocen | GET | `/dziennik/wykresyocen/` | `semestr`, dodatkowe dane serii |
| Zestawienie frekwencji | GET | `/dziennik/statystykafrekwencji` | Potwierdź zakres w treści |
| Przegląd nieobecności | GET | `/dziennik/obecnosci` | Szczegóły także w ukrytych wierszach |
| Frekwencja tygodniowa | GET | `/dziennik/frekwencja` | `data_poniedzialek`, `uczen`; zakres sprawdzony w wyniku |
| Plan tygodnia | GET | `/dziennik/planlekcji` | `typ`, `tydzien` z opcji UI |
| Plany zbiorcze | GET | `/dziennik/planzdziennikow`, `/dziennik/planzajec` | Warianty odkrywane z UI |
| Zastępstwa | GET | `/dziennik/zastepstwa` | Nie uruchamiaj przełączników preferencji bez potrzeby |
| Odebrane | GET | `/dziennik/wiadomosci/` | Paginacja `odebrane=N`; osobno sortowanie i filtry |
| Wysłane | GET | `/dziennik/wiadomosciwyslane/` | Paginacja `wyslane=N` |
| Foldery | GET | `/dziennik/folderywiadomosci` | Szczegółowe linki z listy |
| Treść odebranej | GET | `/dziennik/wiadodebrana` | `id`; może oznaczać jako przeczytaną |
| Treść wysłanej | GET | `/dziennik/wiadwyslana/` | `id` |
| Załącznik wiadomości | GET | `/dziennik/wiadodebrana/` lub `/dziennik/wiadwyslana/` | `id`, `zalacznik` z odnośnika |
| Zadania | GET | `/dziennik/zadaniadomowe`, `/dziennik/zadaniadomowearchiwalne/` | Paginacja odkrywana z UI |
| Szczegół zadania | GET | `/dziennik/wyslijzadanie/` | `id_zadania`, `uczen`, `o`, czasem `strona`; nie wysyłaj formularza |
| Załącznik zadania | GET | `/dziennik/wyslijzadanie/` | Parametry z dokładnego odnośnika, m.in. `zalacznik` |
| Wyszukiwarka zadań | GET | `/dziennik/wyszukiwarkazadan` | `f`; wyniki nie zastępują pełnej listy |
| Testy | GET | `/dziennik/sprawdziany`, `/dziennik/sprawdzianyarchiwalne/` | Archiwum: `uczen`, `strona` z UI |
| Kalendarz | GET | `/dziennik/kalendarzklasowy`, `/dziennik/kalendarz` | DOM i literalna tablica wydarzeń |
| Szczegół wydarzenia | POST | `/dziennik/ajaxkalendarzklasowy` | Formularz: `typ`, `uczen`, `id`; operacja odczytu zaobserwowana w UI |
| Lista plików | GET | `/dziennik/bazaplikow` | Wiersze zawierają identyfikatory |
| Plik z biblioteki | GET | `/dziennik/bazaplikow/` | `pobierz` z rzeczywistego handlera |
| Zachowanie | GET | `/dziennik/zachowanie` | Dane dostępne dla konta |
| Komunikaty/biblioteka | GET | `/dziennik/komunikaty`, `/dziennik/biblioteka` | Biblioteka szkolna to inny moduł niż pliki |
| Oświadczenia/ankiety | GET | `/dziennik/oswiadczenia`, `/dziennik/ankiety` | Odczyt treści i istniejących stanów; bez odpowiedzi/akceptacji |
| Profil | GET | `/dziennik/edytujprofil`, `/dziennik/scalkontaemailem` | Odczyt istniejących wartości, bez zapisu |
| Urządzenia i logowania | GET | `/dziennik/mojeurzadzenia`, `/dziennik/mojelogowania` | Bez rejestracji/odwoływania dostępu |
| Należności/wpłaty | GET | `/dziennik/zbiorki`, `/dziennik/wplaty` | Bez inicjowania płatności |

Odpowiedniki mobilne odkrywaj z mapy strony. Nie zakładaj, że mechaniczna zamiana `/dziennik/` na `/mobile/` daje działający widok. Niektóre takie ścieżki przekierowywały na stronę główną.

## Przykład HTTP w istniejącym kontekście Playwright

Poniższy fragment zakłada, że `page` wskazuje już właściwą zalogowaną kartę. Korzysta z API Playwright 1.64.1:

```js
const origin = 'https://school.example';
const response = await page.context().request.get(
  origin + '/dziennik/statystykafrekwencji',
  { timeout: 20000, maxRedirects: 0 }
);
try {
  if (response.status() !== 200) throw new Error('Unexpected response');
  const html = await response.text();
  // Sprawdź konto, tytuł, nagłówki i zakres. Następnie parsuj HTML jako dane.
  // Nie zapisuj odpowiedzi strony logowania jako raportu frekwencji.
} finally {
  await response.dispose();
}
```

Odczyt HTTP nie zmienia bieżącego widoku karty, ale może aktualizować sesję i liczniki serwera. Jeżeli potrzebujesz DOM po JavaScript albo HTTP otrzymuje inną odpowiedź, użyj normalnej nawigacji w przeglądarce.

## Szczegóły kalendarza: formularzowy POST

Parametry odczytaj z aktualnej tablicy wydarzeń. Przykład nie powinien dostać identyfikatorów wygenerowanych losowo ani z innego konta:

```js
const params = {
  typ: 'WARTOSC_Z_WYDARZENIA',
  uczen: 'ID_Z_UI',
  id: 'ID_Z_UI',
};
const response = await page.context().request.post(
  'https://school.example/dziennik/ajaxkalendarzklasowy',
  {
    form: params,
    headers: { 'X-Requested-With': 'XMLHttpRequest' },
    timeout: 15000,
    maxRedirects: 0,
  }
);
try {
  const html = await response.text();
  if (response.status() !== 200 || !html.trim()) throw new Error('Missing details');
  // Sprawdź zgodność wydarzenia i oczyść HTML przed zapisem.
} finally {
  await response.dispose();
}
```

Jeśli konieczny jest transport samej przeglądarki, ten sam rozpoznany odczyt można wykonać jej `fetch`, np. przez własny kod w DevTools lub `page.evaluate`:

```js
const result = await page.evaluate(async params => {
  const response = await fetch('/dziennik/ajaxkalendarzklasowy', {
    method: 'POST',
    credentials: 'same-origin',
    redirect: 'error',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
      'X-Requested-With': 'XMLHttpRequest',
    },
    body: new URLSearchParams(params).toString(),
  });
  return { status: response.status, html: await response.text() };
}, params);
```

To stały, własny kod odczytu. Nie wykonuj JavaScriptu pobranego w odpowiedzi. Endpoint `ajaxkalendarzklasowynowywpis` jest inną operacją i nie należy do tego przepisu.

## Pliki binarne

Zwykły klient zwraca bajty bez kontenera REA:

```js
const response = await page.context().request.get(attachmentUrl, {
  timeout: 20000,
  maxRedirects: 0,
});
try {
  if (response.status() !== 200) throw new Error('Download failed');
  const bytes = await response.body(); // Buffer
  const headers = response.headers();
  // Sprawdź oczekiwany typ, rozmiar, nazwę; policz SHA-256 bajtów.
  // Zapisz plik z bezpieczną nazwą i powiązaniem do rekordu.
} finally {
  await response.dispose();
}
```

`attachmentUrl` musi pochodzić z odnośnika w dostępnym rekordzie. Przed żądaniem potwierdź origin i dozwolony wariant odczytu. `Content-Length` może opisywać skompresowaną transmisję; nie porównuj go bezwarunkowo z rozmiarem zdekodowanego `Buffer`. W manifeście zapisuj liczbę faktycznie otrzymanych bajtów i ich SHA-256. Hash policzony lokalnie wykrywa późniejszą zmianę pliku, ale nie jest niezależnym potwierdzeniem zgodności z serwerem, jeśli serwer nie podał własnego sumowania.

Dla przekierowania sprawdź `Location` i zakres dostępu przed kolejnym żądaniem. Nie podążaj bez kontroli na inną domenę. Typ HTML jest błędem, jeśli oczekiwano np. PDF i otrzymano stronę logowania; świadomie załączony plik HTML wymaga innej walidacji.

## Operacje wykluczone z automatycznego odczytu

Nie wykonuj wariantów `archiwizuj`, `skasuj`, `kosz`, `oznaczenieGwiazdka`, `zmien_status_zrobienia` ani zapisów profilu, urządzeń, 2FA, haseł, odpowiedzi, deklaracji, usprawiedliwień i płatności. Prefiks ścieżki nie wystarcza do klasyfikacji — te same widoki mają warianty odczytu i zapisu.

`pokazkosz` wyświetla widok skrzynki; nie jest tym samym co operacja `kosz`. Odczyt treści wiadomości może zmienić jej status przeczytania. W dzienniku kolekcji odnotuj takie dopuszczone skutki uboczne.

## Źródła

API przykładów zweryfikowano w dokumentacji Playwright 1.64.1: [współdzielenie sesji i żądania](https://github.com/microsoft/playwright/blob/v1.64.1/docs/src/api/class-apirequestcontext.md), [APIResponse i bajty odpowiedzi](https://github.com/microsoft/playwright/blob/v1.64.1/docs/src/api/class-apiresponse.md). Semantykę endpointów aplikacji ustalono z jej UI i obserwacji odczytów; nie należy traktować jej jako gwarancji stabilności producenta.
