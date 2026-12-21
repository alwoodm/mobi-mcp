# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.3.1] - 2026-12-21

### Fixed
- `list_homework` failed with "unknown layout" when there was no current homework.
- `list_grades` with `final_only` failed with "unknown layout" when a teacher added a
  justification to a final grade.

## [0.3.0] - 2026-12-14

### Added
- `read_attachment` shows PDF pages as images (`page`), and does so by itself for a PDF
  without a text layer. It also reads old Word files (`.doc`).
- `list_grades` has `summary`: one line per subject with all its marks.
- Homework, exams and calendar events link back to the register.
- A substituted lesson names the lesson it replaces; its status is `substituted`.

### Changed
- `list_exams` shows the whole topic.
- `get_context` lists each teacher once.
- New dependencies: `pypdfium2` and `pillow` draw PDF pages, `olefile` opens `.doc` files.

### Fixed
- `get_attendance` failed when the range started before the school year.
- A page the parser does not recognise is asked for once more; if it is still unknown, it is
  saved under `unrecognized/` in the data folder.

## [0.2.3] - 2026-11-28

### Fixed
- `get_homework` failed with "unknown layout" on a task whose answer carries a file.
- `get_message` with an ID the folder does not hold now says so, instead of "unknown layout".
- Open client registration can no longer grow the database without bound: beyond the newest
  100 clients, one that never signed in is dropped.

### Changed
- The English readme is a full translation; `SECURITY.md` describes reporting and known limits.
- A release runs the checks before it publishes the image.

## [0.2.2] - 2026-11-25

### Added
- `list_grades` shows the numeric value of marks like `5-` and a weighted average per subject.
- The server sends instructions that tell the assistant to pass on page links and to use the
  register's values.

## [0.2.1] - 2026-11-25

### Added
- `list_grades` shows what each grade is for and links the grades page; `get_message` links
  the message.

### Fixed
- Attendance left out every Friday: the page keeps it in a second table.
- A week with a day without lessons no longer fails with "unknown layout".

### Changed
- `get_attendance` reads up to 26 weeks in one call, up from 8.

## [0.2.0] - 2026-11-24

### Added
- `download_attachment` returns a signed download link over HTTP, valid for 7 days, so remote
  clients and the user can get the file itself.

### Changed
- `compose.yaml` builds from source; the readme shows the setup that runs the published image.
- The legacy grades command and the research notes were removed.

## [0.1.0] - 2026-11-24

### Added
- Read-only MCP server for one mobiDziennik student account (stdio and http transports).
- Read-only REST API at `/api/v1` with an OpenAPI description, behind the same bearer token.
- Docker image, Compose file and tagged releases to `ghcr.io`.
