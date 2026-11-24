# REST API

Read-only JSON over the same service layer as the MCP tools, for a website or
app. HTTP transport only, under `/api/v1`. See
[ADR-0008](adr/0008-rest-api.md).

## Conventions

- **Authentication.** Every request, including `/api/v1/openapi.json` and
  `/api/v1/docs`, needs `Authorization: Bearer <token>`: `MOBI_API_KEY` or a
  token issued through OAuth. Without one: `401`.
- **GET only.** Any other method on an endpoint: `405`.
- **Body.** The service models (`mobidziennik/models/`), not the text rows of
  the tools. Lists: `items`, `total` (matching records before `limit`),
  `as_of`, `stale`. One record: `item`, `as_of`, `stale`.
- **Filters** are the tools' ([tools.md](tools.md)), with `from` instead of
  `from_`. `limit` defaults to 20, at most 100. `refresh=true` forces a fetch.
- **Errors** are `{"detail": "<what to change>"}`: `400` for a bad filter or
  a week the school does not offer, `404` for an unknown ID (list first),
  `502` when the school cannot be read (unknown page layout, server down),
  `422` for a value of the wrong type. The texts are shared with the tools, so
  they use the tool names: `from_` is `from`, `list_messages` is
  `GET /messages`.

## Endpoints

| Path | Filters | Body |
|---|---|---|
| `/context` | none | `item`: student, school, term |
| `/grades` | `subject`, `term`, `from`, `to`, `final_only`, `limit` | `Grade`, or `ClassificationGrade` with `final_only` |
| `/attendance` | `subject`, `from`, `to`, `status`, `limit` | `AttendanceRecord`, plus `summaries` |
| `/timetable` | `date` or `week`, `include_substitutions` | `TimetableEntry`, plus `substitutions` |
| `/messages` | `folder`, `unread_only`, `sender`, `query`, `from`, `to`, `limit` | `MessageSummary`, plus `note` when the search was capped |
| `/messages/{id}` | `folder` | `Message`. Marks the message as read on the school server. |
| `/homework` | `subject`, `due_from`, `due_to`, `include_archived`, `limit` | `Assignment` |
| `/homework/{id}` | none | `Assignment`, plus `answers` |
| `/exams` | `subject`, `from`, `to`, `include_archived`, `limit` | `Assessment` |
| `/calendar` | `from`, `to`, `kind`, `limit` | `CalendarEvent` |
| `/calendar/{id}` | none | `CalendarEvent` with its detail text |
| `/announcements` | `from`, `to`, `limit` | `Announcement` |
| `/behavior` | `from`, `to`, `kind`, `limit` | `BehaviorEntry` |
| `/files` | `query`, `limit` | `id` and `file` (`Attachment`) |

IDs for `{id}` are `source_ref.source_key` of a listed record; list first.

```sh
curl -H "Authorization: Bearer $MOBI_API_KEY" "https://<address>/api/v1/grades?subject=matematyka"
```

## Not exposed

`get_overview` (it moves the "new since" mark shared with MCP) and attachment
download or text extraction.
