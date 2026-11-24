# Architecture decision records

Each record states one decision, why it was taken and what it costs.
All were decided on 2026-11-23.

| No. | Decision |
|---|---|
| [0001](0001-mcp-server-first.md) | The product is an MCP server for one self-hosted account |
| [0002](0002-sqlite-store.md) | Results are saved in a generic SQLite store and served from it while fresh |
| [0003](0003-read-only.md) | Read-only, with sensitive account pages left out |
| [0004](0004-transports-and-auth.md) | stdio and HTTP; own OAuth with an API key as the login |
| [0005](0005-token-budget.md) | One tool per section, compact bounded output |
| [0006](0006-python-and-tooling.md) | Python 3.14 and the tooling around it |
| [0007](0007-distribution-and-legal.md) | Docker image, SemVer, MIT licence, disclaimer |
| [0008](0008-rest-api.md) | A read-only REST API beside MCP (2026-11-24) |
