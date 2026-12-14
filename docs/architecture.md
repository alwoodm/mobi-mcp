# Architecture

mobi-mcp is a read-only MCP server for one student account on mobiDziennik
(WizjaNet). It logs in like a browser, parses the HTML pages, stores what it
read in a local SQLite file, and answers questions through MCP tools.

Decisions and their reasons are in [adr/](adr/). The tool contract is in
[tools.md](tools.md), the REST API in [api.md](api.md). What is planned and what is not is in
[roadmap.md](roadmap.md).

## Flow of one tool call

```
MCP client (Claude Code, claude.ai, …)
   │  stdio, or streamable HTTP with OAuth / API key
   ▼
server/       tool functions: validate filters, call the service, render rows
   ▼
service/      one function per section: fresh snapshot in the store? use it.
   │          Otherwise fetch, parse, save, return. Fetch failed? serve the
   │          last snapshot and say how old it is.
   ├──► store.py     SQLite: snapshots, records with first-seen dates, OAuth state
   └──► client.py    Session: login once, re-login on expiry, throttle, origin lock
          ▼
        parsers/     one module per section: HTML in, Pydantic models out
```

## Modules

| Module | Responsibility | May import |
|---|---|---|
| `mobidziennik/models/` | Pydantic v2 models for every section | nothing internal |
| `mobidziennik/parsers/` | Pure functions: HTML text to models, downloaded file bytes to text and page images (`documents.py`, with `pypdf`, `pypdfium2` and `olefile`). No network, no clock. | `models`, `normalization`, `errors` |
| `mobidziennik/client.py` | `Session`: login, GET/POST, redirects locked to the school origin, re-login, request delay | `errors`, `config` |
| `mobidziennik/store.py` | SQLite access through the standard library `sqlite3` | `models` |
| `mobidziennik/service/` | `core.py` (cache-or-fetch, TTLs) plus one module per section; the only place that joins client, parsers and store | all of the above |
| `mobidziennik/render/` | `common.py` (limits, the "N more" footer, input checks) plus one module per section for its rows; `render/__init__.py` re-exports all | `models` |
| `mobidziennik/server/` | `core.py` (the `MCPServer`, `service()`, shared parameter types, the error decorator) plus one module per section with its tools and their `find_*` filter functions; `app.py` (HTTP app, download links, `main`); `server/__init__.py` imports the sections in tool order | `service`, `render`, `models`, `auth`, `config`, `errors`, `links`, `api` (inside `http_app` only) |
| `mobidziennik/api.py` | FastAPI app for `/api/v1`: GET endpoints over the `find_*` functions | `server`, `render`, `models`, `service`, `errors` |
| `mobidziennik/auth.py` | OAuth provider and API-key check for HTTP | `store`, `config` |
| `mobidziennik/config.py` | Settings read from environment variables | nothing internal |

Parsers stay pure so every one of them is tested against a saved page in
`tests/fixtures/` without a network or an account.

## Storage

One SQLite file at `$MOBI_DATA_DIR/mobi.sqlite` (default `./data`, git-ignored),
created with mode `0600`.

| Table | Content | Used for |
|---|---|---|
| `snapshots` | section, scope key, fetch time, parsed result as JSON | cache with a time-to-live per section; stale fallback |
| `records` | section, source ID, first seen, last seen, payload JSON | "what is new since…" in `get_overview`; history |
| `oauth_clients`, `oauth_tokens` | registered MCP clients and issued tokens (hashed) | clients stay signed in across restarts |

This is a generic store, not a relational model of the school data; see
[ADR-0002](adr/0002-sqlite-store.md).

Downloaded attachments go to `$MOBI_DATA_DIR/files/`.

## Configuration

| Variable | Meaning |
|---|---|
| `MOBI_BASE_URL` | School address, HTTPS, no path |
| `MOBI_LOGIN`, `MOBI_PASSWORD` | Student account; never logged, never returned by a tool |
| `MOBI_DATA_DIR` | Folder for the SQLite file and downloads |
| `MOBI_API_KEY` | HTTP only: the secret typed on the OAuth login page and accepted as a bearer token; at least 32 characters |
| `MOBI_PUBLIC_URL` | HTTP only: the public HTTPS address with no path, used as the OAuth issuer (`http://127.0.0.1` or `http://localhost` for local tests) |

## Transports and authentication

- **stdio**: started by a local client. No authentication; the operating
  system user is the boundary.
- **Streamable HTTP**: for a home server behind a tunnel. Every request needs
  a bearer token. Clients that register themselves (such as claude.ai)
  obtain one through the OAuth flow served by the MCP SDK's built-in
  endpoints; the login page asks for `MOBI_API_KEY`. Any other client may
  send `MOBI_API_KEY` directly as the bearer token.
- **Limits on what needs no sign-in**: after 5 wrong keys the login page
  refuses every attempt for 15 minutes. The count is shared, because there is
  one user, so anyone who can reach the page can pause OAuth sign-in; issued
  tokens and the direct key keep working. Client registration is open, as
  OAuth clients need it; the store keeps the newest 100 clients plus every
  client that holds a token.
- **Download links**: `/files/<name>?exp=…&sig=…` needs no token. The link is
  signed with `MOBI_API_KEY` (HMAC-SHA256 over the file name and expiry) and
  works for 7 days; changing the key cancels every link. Files are always
  sent as a download, never rendered.

## REST API

The HTTP transport also mounts a FastAPI app at `/api/v1`
([api.md](api.md), [ADR-0008](adr/0008-rest-api.md)). It sits behind the same
bearer check as `/mcp`, answers GET only, and returns the service models as
JSON with `as_of` and `stale`. Each endpoint calls the same `find_*` function
as its tool, on the same `Service`, in a worker thread as the tools run.
Source errors become `502`, unknown IDs `404`, bad filters `400`.

## Rules that hold everywhere

1. Read-only. No tool sends a form that changes anything, and the operations
   listed as excluded in [http-reference.md](http-reference.md) are never called.
   One accepted side effect: opening a message body can mark it as read.
2. Requests never leave the configured school origin.
3. One login per process, no automatic password retries, a delay between requests.
4. An unknown page layout is an error, never an empty list. A tool asks for the page once
   more; if it is still unknown, the page is saved under `unrecognized/` in the data folder.
5. No real account data in git: fixtures are sanitized, the data folder is ignored.

## Stack

Python 3.14, the official `mcp` SDK v2, FastAPI (REST API), HTTPX, Beautiful Soup, Pydantic v2, pypdf,
pypdfium2 and Pillow (PDF pages as images), olefile (old Word files),
`sqlite3`, `uv`, `ruff`, strict type checking, `pytest`, Docker.
