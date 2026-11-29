# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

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
