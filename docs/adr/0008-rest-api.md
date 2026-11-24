# ADR-0008: A read-only REST API beside MCP

**Status:** accepted, 2026-11-24

## Decision

The HTTP transport also serves a JSON API at `/api/v1`, built with FastAPI and
mounted in the same Starlette app as `/mcp`.

- GET only, one endpoint per section, the same filters as the matching tool.
- The body is the service layer's Pydantic models plus `as_of` and `stale`.
- The same bearer check as `/mcp`: `MOBI_API_KEY` or an OAuth-issued token.
  The OpenAPI document and the docs page need it too.
- The tools' filter code is shared, not copied: each tool calls a `find_*`
  function in `server.py` that the API calls too.
- One process, one session, one store. Endpoints run in worker threads, as
  the MCP SDK runs the tools.

## Why

- A website or app can use the parsers without speaking MCP.
- FastAPI produces the OpenAPI description and validation from the existing
  models, so the layer stays thin.

## Cost

- A new dependency, `fastapi`.
- The models are now a public contract: a renamed field is a breaking change
  under SemVer, as a renamed tool is.
- The docs page cannot load in a plain browser, which sends no bearer token.
