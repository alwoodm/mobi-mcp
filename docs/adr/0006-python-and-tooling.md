# ADR-0006: Python 3.14 and the tooling around it

**Status:** accepted, 2026-11-23

## Decision

- Python 3.14. Python 3.15 was released on 2026-10-09; its new features (lazy
  imports, `frozendict`, a sentinel type, a profiler) do not help a scraper,
  and it is too new to be the only supported version.
- The official `mcp` SDK v2, pinned in `uv.lock`.
- HTTPX, Beautiful Soup and Pydantic v2 stay; they work and are current.
- `sqlite3` from the standard library; no ORM.
- `ruff` for linting and formatting, a type checker in strict mode, `pytest`
  (it also runs the existing `unittest` tests).
- One GitHub Actions workflow: lint, types, tests, Docker build.
- The HTTP client stays synchronous.

## Why

- Each kept library already has working code and tests behind it.
- One user makes one request at a time, so async would add code without
  changing behavior.

## Cost

- A synchronous session serializes requests. A multi-account service would
  need an async client; the session module is the one place to change.
- Beautiful Soup is slower than newer parsers. Pages are small, so this has
  not mattered.
