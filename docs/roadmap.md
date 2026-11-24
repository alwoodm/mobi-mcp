# Roadmap

## Version 1 (in progress)

A read-only MCP server for one student account.

1. Foundations: Python 3.14 project setup, checks in CI, a server that starts.
2. Proof that claude.ai can connect through OAuth over a tunnel.
3. Sanitized test pages for every section.
4. Session handling and the SQLite store.
5. One tool per section, as listed in [tools.md](tools.md).
6. Attachments: download and read.
7. `get_overview` built on first-seen dates.
8. Production authentication, Docker image, Compose file, versioned releases.
9. Polish setup guide and a short English overview.

Version 1 is done when every tool passes its tests on sanitized pages and a
manual run against a real account from claude.ai.

## Later, in this order

| Stage | What | Why it waits |
|---|---|---|
| REST API | Read-only JSON endpoints over the same service layer and models, with an OpenAPI description, so a website or app can use the parsers without MCP | Version 1 ships first; the service layer already returns typed models, so this is a thin layer |
| History | Scheduled sync and the relational model from [sql-design.md](sql-design.md): grade changes over time, trends | Needs version 1 in use to see which questions matter |
| Parent accounts | Several children under one login | No test account yet |
| Teacher accounts | Different pages and permissions | Needs a teacher willing to help |
| Multi-account service | Many users, each with their own school login, and a web interface | Storing other people's school passwords is a separate security and legal project |
| Write operations | Sending messages, submitting homework | Deliberately excluded; see [ADR-0003](adr/0003-read-only.md) |
| PyPI package | `pip install` distribution | Docker and `uv` cover current use |

## Not planned

Bypassing two-factor authentication, guessing record IDs, reading other
students' data, and anything the account cannot see in the browser.
