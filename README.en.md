# mobi-mcp

[![Verify](https://github.com/alwoodm/mobi-mcp/actions/workflows/verify.yml/badge.svg)](https://github.com/alwoodm/mobi-mcp/actions/workflows/verify.yml)

[Polski](readme.md)

Ask your AI assistant about school and let it look the answer up in
mobiDziennik, a school register used in Poland:

- "What grade did I just get in Polish?"
- "What homework is due this week?"
- "Are there any substitutions tomorrow?"
- "When is my next test and what is it on?"
- "Read the attachment from my form teacher's last message."

mobi-mcp is a small server that signs in to **your own student account** and
gives its data to an assistant (Claude, Cursor and other programs that speak
the [Model Context Protocol](https://modelcontextprotocol.io)). You run it
yourself, so your password and data stay with you.

mobiDziennik has no public API. The server signs in like a browser, reads the
HTML pages, keeps a local copy in SQLite and offers the result as small,
filterable tools.

> Unofficial and educational. Not affiliated with WizjaNet. Use it only with
> your own account, and check your school's and the vendor's terms yourself.

## What is under the hood

mobiDziennik offers no API, so this project reads a website built for people
and turns it into something a program can rely on.

- **Parsers that refuse to guess.** Each page has a pure parser, tested
  against a saved and anonymised copy of the real page. A page that does not
  look as expected is an error, never an empty list, so the assistant cannot
  tell a student "no homework" by mistake.
- **Read-only by construction.** The HTTP client sends requests only to the
  school's address, refuses redirects elsewhere and allows a short, explicit
  list of form posts. Tests cover each of these rules.
- **Its own sign-in.** An OAuth 2.1 flow with PKCE for clients such as
  claude.ai, hashed tokens, single-use codes, and signed, expiring download
  links for attachments.
- **Two interfaces, one core.** 17 MCP tools and a 14-endpoint REST API with
  an OpenAPI description share the same filters and the same local SQLite
  cache, which also serves the last known data when the school is down.
- **Built to be maintained.** Python 3.14 with strict type checking, 400+
  tests, linting, a CI pipeline, and a multi-architecture Docker image
  published on every tagged release. Design choices are recorded as short
  [decision records](docs/adr/README.md).

It is in daily use on a real account. The [changelog](CHANGELOG.md) shows the
bugs that real use found and how they were fixed.

## Good to know

- **It changes nothing.** The server only reads. It sends no messages, hands
  in no homework and changes no settings. One exception: opening a message can
  mark it as read.
- **One student account.** Parent and teacher accounts are not supported.
- **No two-factor sign-in.**

## Install (Docker)

You need a computer or server with Docker. You do not need to clone the
repository.

**1.** Save this file as `compose.yaml` and fill in your values:

```yaml
services:
  mobi-mcp:
    image: ghcr.io/alwoodm/mobi-mcp:latest
    environment:
      MOBI_BASE_URL: https://your-school.mobidziennik.pl  # the school's address
      MOBI_LOGIN: your-login                              # the student account
      MOBI_PASSWORD: "your-password"
      MOBI_API_KEY: "paste-the-output-of-openssl-rand-hex-32"  # your key to the server, 32+ characters
      MOBI_PUBLIC_URL: https://mobi.example               # public HTTPS address, no path
    volumes:
      - mobi-data:/data
    restart: unless-stopped

volumes:
  mobi-data:
```

**2.** Start it:

```sh
chmod 600 compose.yaml   # the file holds a password
docker compose up -d
```

**3.** Make the server reachable, if you want to use it away from home.

The container publishes no port. The server listens on the Docker network at
`http://mobi-mcp:8000`. Reach it through a tunnel or reverse proxy on the same
network, or add `ports: ["8000:8000"]` to the service.

Do not rewrite the Host header on the way: the server expects the name from
`MOBI_PUBLIC_URL`.

Update: `docker compose pull && docker compose up -d`.

Build from source: clone the repository, copy `.env.example` to `.env` and run
`docker compose up -d --build`. This variant publishes port 8000.

## Connect an assistant

The server address is `https://<your-address>/mcp`. An assistant signs in one
of two ways, depending on the program.

**OAuth** (for example claude.ai): add a custom connector with that address
and leave the client ID and secret empty. On the login page, enter
`MOBI_API_KEY`.

**Header** (for example Claude Code, Cursor, VS Code):

```sh
claude mcp add --transport http mobi https://<your-address>/mcp \
  --header "Authorization: Bearer <MOBI_API_KEY>"
```

```json
{
  "mcpServers": {
    "mobi": {
      "url": "https://<your-address>/mcp",
      "headers": { "Authorization": "Bearer <MOBI_API_KEY>" }
    }
  }
}
```

Field names in the configuration file differ between clients.

## REST API

Want to build your own site or app? The same data is available as read-only
JSON at `https://<your-address>/api/v1` (for example `/api/v1/grades`). Every
request needs the header `Authorization: Bearer <MOBI_API_KEY>`. Endpoints:
[docs/api.md](docs/api.md).

## Without Docker (stdio)

Local, with no tunnel and no key. Needs [uv](https://docs.astral.sh/uv/) and a
cloned repository with a `.env` file:

```sh
claude mcp add mobi -- uv run --directory "$PWD" --env-file .env mobi-mcp --transport stdio
```

## What the assistant can look up

You do not need to know these names: the assistant picks the right tool.

| Tool | Returns |
|---|---|
| `get_context` | student, class, term, subjects |
| `get_overview` | what is new since last time |
| `list_grades` | grades, with weighted averages |
| `get_attendance` | attendance |
| `get_timetable` | timetable and substitutions |
| `list_messages`, `get_message` | messages |
| `list_homework`, `get_homework` | homework |
| `list_exams` | tests |
| `list_calendar`, `get_calendar_event` | calendar |
| `list_announcements` | announcements |
| `list_behavior` | behaviour notes |
| `list_files` | the school's file library |
| `download_attachment`, `read_attachment` | attachments |

Filters and answer format: [docs/tools.md](docs/tools.md).

`download_attachment` returns a link to the file. The link works without
sign-in for 7 days, so treat it like a password to that file. Changing
`MOBI_API_KEY` cancels all links.

## Where your data lives

Results, client tokens (hashed) and downloaded attachments are kept in the
`mobi-data` volume (locally in `./data`). The school password is not stored.
To delete everything: `docker compose down -v`.

## Troubleshooting

| Symptom | What to do |
|---|---|
| Wrong password | Fix the value and restart. The server does not retry the login, so the account is not locked. |
| "unknown layout" error | The register changed a page. [Report it](https://github.com/alwoodm/mobi-mcp/issues), without personal data. The server keeps such a page in the `unrecognized` folder of the data volume; it holds your data, so do not post it in public. |
| The word `STALE` | The school server does not answer; you see the last saved copy. Try later. |
| Old data | Ask the assistant to refresh (`refresh=true`). |
| Response 421 | The Host header does not match `MOBI_PUBLIC_URL`. |
| The login page refuses the right key | After 5 wrong keys, OAuth sign-in pauses for 15 minutes for everyone. Wait. The `Authorization` header keeps working. |

## Documentation

[Architecture](docs/architecture.md) ·
[tools](docs/tools.md) ·
[REST API](docs/api.md) ·
[school pages](docs/http-reference.md) ·
[decisions](docs/adr/README.md) ·
[roadmap](docs/roadmap.md)

Before changing code: `uv sync && scripts/check.sh`.

Report a security problem privately: [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE)
