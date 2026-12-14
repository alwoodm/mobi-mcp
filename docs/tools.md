# Tool contract

All tools are read-only and carry the `read_only_hint` annotation. Names and
descriptions are English with the Polish term beside it, for example
"grades (oceny)". Values in results stay as the school wrote them.

## Conventions for every tool

- **Compact rows.** A list tool returns one short text line per record with
  its ID first, not nested JSON.
- **Bounded.** `limit` defaults to 20, maximum 100. When more records match,
  the result ends with `… N more. Narrow the filter or raise limit.`
- **Details on demand.** Long text, raw source fields and attachment lists are
  returned only by the `get_*` tool for one ID.
- **Freshness.** Results come from the local store when it is fresh enough.
  Each result ends with `as of <time>`. `refresh=true` forces a new fetch.
  If the school server cannot be reached, the last stored result is returned
  and marked `STALE`.
- **Errors tell the caller what to change**, for example
  `Unknown subject "matma". Call get_context for the valid list.`
- **Dates** are ISO (`2026-11-23`); `from` and `to` are inclusive.

## Tools

| Tool | Filters | Returns |
|---|---|---|
| `get_context` | none | Student, class, current term, subjects, teachers, available sections, disclaimer |
| `get_overview` | `since` (default: last call or 7 days) | New grades, unread messages, upcoming exams and homework, today's substitutions |
| `list_grades` (oceny) | `subject`, `term`, `from`, `to`, `final_only`, `summary`, `limit` | ID, date, subject, grade with its numeric value, weight, category, what the grade is for, teacher; weighted average per subject, page link. With `summary`: one line per subject with all its marks |
| `get_attendance` (frekwencja) | `from`, `to`, `subject`, `status`, `limit` | Summary percentages, then matching records. A week outside the school year has no records |
| `get_timetable` (plan lekcji) | `date` or `week`, `include_substitutions` (default true) | Lessons per day; a substituted lesson names the new teacher and the lesson it replaces |
| `list_messages` (wiadomości) | `folder` (inbox, sent), `unread_only`, `sender`, `query`, `from`, `to`, `limit` | ID, date, sender, subject, unread flag, attachment count |
| `get_message` | `id` | Full body, attachment IDs and a link to the message. Marks the message as read on the server. |
| `list_homework` (zadania domowe) | `subject`, `due_from`, `due_to`, `include_archived`, `limit` | ID, subject, title, due date, status, page link |
| `get_homework` | `id` | Full task text, existing answers, attachment IDs, a link to the task |
| `list_exams` (sprawdziany) | `subject`, `from`, `to`, `include_archived`, `limit` | Date, subject, kind, full topic, page link |
| `list_calendar` (kalendarz) | `from`, `to`, `kind`, `limit` | ID, date, kind, title, page link |
| `get_calendar_event` | `id` | Full event details, page link |
| `list_announcements` (komunikaty) | `from`, `to`, `limit` | Date, author, title, first line |
| `list_behavior` (zachowanie) | `from`, `to`, `kind`, `limit` | Date, kind, points, teacher, note |
| `list_files` (baza plików) | `query`, `limit` | ID, name, size, where it is attached |
| `download_attachment` | `id` | Saves one file under the data folder (once, at most 25 MB); returns its size, content type and, over HTTP, a download link that works without sign-in for 7 days (over stdio: the local path) |
| `read_attachment` | `id`, `max_chars` (default 8000), `page` | Extracted text for PDF, DOCX, DOC, plain text, CSV and Markdown; the image for PNG, JPEG, GIF and WebP up to 5 MB. With `page`, or for a PDF without a text layer: up to 5 PDF pages as images. Other types return metadata only |

A message or task can have several files; each has its own ID and is read or
downloaded one at a time.

## Deliberately not exposed

Profile, registered devices, login history, payments, declarations, surveys
with answers, and every operation that writes. See
[ADR-0003](adr/0003-read-only.md).
