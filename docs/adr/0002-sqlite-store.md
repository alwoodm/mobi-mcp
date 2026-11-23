# ADR-0002: Results are saved in a generic SQLite store

**Status:** accepted, 2026-11-23

## Decision

Every successful fetch is saved to one SQLite file through the standard
library. Tools answer from the store while a snapshot is fresh and fetch again
when it is not. The store keeps two generic tables, `snapshots` and `records`
(payload as JSON, with first-seen and last-seen times), plus OAuth state.

Default time-to-live: 5 minutes for messages, substitutions and the overview;
30 minutes for grades, attendance, homework, exams and calendar; 24 hours for
the timetable, context and file list. `refresh=true` bypasses it.

## Why

- A model asks several questions about the same page in a row; without a
  cache each one hits the school server.
- First-seen times make "what is new" possible without a scheduler.
- If the school server is down, the last result can still be served, marked
  as stale.
- The full relational model in [sql-design.md](../sql-design.md) has about 30
  tables. Building it before any tool exists would be design ahead of need.

## Cost

- Private school data sits unencrypted in a file on disk. The file is created
  with mode `0600`, and the data folder is git-ignored.
- JSON payloads cannot be queried by SQL in a useful way. Trend questions
  wait for the relational stage on the roadmap.
- No background sync: data is only as new as the last tool call.
