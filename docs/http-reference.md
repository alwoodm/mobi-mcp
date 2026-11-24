# School pages the server reads

mobiDziennik has no public API. These paths were observed in November 2026 on
a student account. They are not a vendor contract and can change; when a page
changes, the parser raises an error instead of returning an empty list.

All requests go to `MOBI_BASE_URL` and nowhere else.

| Section | Method | Path |
|---|---|---|
| Context | GET | `/mobile/glowna` |
| Grades | GET | `/mobile/oceny` |
| Attendance summary | GET | `/dziennik/statystykafrekwencji` |
| Attendance by week | GET | `/dziennik/frekwencja` |
| Timetable | GET | `/dziennik/planlekcji` |
| Substitutions | GET | `/dziennik/zastepstwa` |
| Message lists | GET | `/dziennik/wiadomosci/`, `/dziennik/wiadomosciwyslane/` |
| Message body and attachments | GET | `/dziennik/wiadodebrana/`, `/dziennik/wiadwyslana/` |
| Homework lists | GET | `/dziennik/zadaniadomowe`, `/dziennik/zadaniadomowearchiwalne` |
| Homework detail and attachments | GET | `/dziennik/wyslijzadanie/` |
| Exams | GET | `/dziennik/sprawdziany`, `/dziennik/sprawdzianyarchiwalne/` |
| Calendar | GET | `/dziennik/kalendarzklasowy`, `/dziennik/kalendarz` |
| Calendar event detail | POST | `/dziennik/ajaxkalendarzklasowy` |
| Announcements | GET | `/dziennik/komunikaty` |
| Behavior | GET | `/dziennik/zachowanie` |
| File library | GET | `/dziennik/bazaplikow` |

The calendar detail request is a POST because the school's own page reads it
that way (form fields `typ`, `uczen`, `id`, header
`X-Requested-With: XMLHttpRequest`). It changes nothing.

Record IDs always come from a page the account can see. They are never guessed.

## Excluded operations

The server never calls:

- the `archiwizuj`, `skasuj`, `kosz`, `oznaczenieGwiazdka` and
  `zmien_status_zrobienia` variants of any page;
- anything that saves a profile, device, password or two-factor setting;
- anything that sends a message, an answer, a declaration, an absence excuse
  or a payment;
- `/dziennik/ajaxkalendarzklasowynowywpis`.

A path prefix does not tell reads from writes: the same page can have both
variants, so each request is listed above explicitly.

One side effect is accepted: opening a received message can mark it as read.
