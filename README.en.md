# mobi-mcp

[Polski](readme.md)

A read-only [Model Context Protocol](https://modelcontextprotocol.io) server
for mobiDziennik, a school register used in Poland. It lets an assistant such
as Claude answer questions like "what are my grades in physics?" or "what
changed in tomorrow's timetable?" from the user's own student account.

mobiDziennik has no public API. The server signs in like a browser, parses
the HTML pages into validated models, saves the results in a local SQLite
file, and exposes them as compact, filterable tools.

**Status:** version 0.1.0. The stdio and HTTP servers, all sections listed in
[docs/tools.md](docs/tools.md), the Docker image and sign-in from claude.ai
are built. It works with any MCP client: OAuth for clients that register
themselves (such as claude.ai), or `MOBI_API_KEY` as a bearer header.
Setup instructions are in the Polish [readme.md](readme.md). In short:
download `compose.yaml` and `env.example` from the latest release (no clone
needed; the image comes from `ghcr.io/alwoodm/mobi-mcp`), fill in `.env`, run
`docker compose up -d`. Or, from a clone, `uv run mobi-mcp --transport stdio`.
See the [roadmap](docs/roadmap.md) for what comes next.

## Where to look

| Document | Content |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Modules, data flow, storage, authentication |
| [docs/tools.md](docs/tools.md) | The tools and the rules that keep their output small |
| [docs/adr/](docs/adr/README.md) | Seven decisions with their reasons and costs |
| [docs/roadmap.md](docs/roadmap.md) | Version 1 scope and what comes later |

The research notes on the school system's pages (`docs/http-reference.md`,
`docs/extraction-recipes.md`, `docs/sql-design.md`) are in Polish.

## Design choices in short

- **Read-only.** No tool can change anything on the school account.
- **Small answers.** Lists return 20 short rows by default; details are
  fetched one record at a time.
- **Saved locally.** Results are cached in SQLite, which also records when
  each item was first seen, so "what is new" needs no scheduler.
- **Two transports.** stdio for local use; HTTP with OAuth or a bearer key
  for a home server reached by any remote MCP client.
- **Tested without an account.** Parsers run against sanitized saved pages.

## Disclaimer

This is an unofficial, educational project. It is not affiliated with or
endorsed by WizjaNet. Use it only with your own account. It makes no claim
that this use is allowed by your school's or the vendor's terms; check that
yourself.
