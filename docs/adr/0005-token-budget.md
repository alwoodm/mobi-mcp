# ADR-0005: One tool per section, compact bounded output

**Status:** accepted, 2026-11-23

## Decision

About 17 tools, one or two per section, each with filters. Lists return short
text rows, 20 by default, with a footer when more match. Full text and raw
fields come only from `get_*` for one ID. `get_context` returns the valid
filter values. The exact contract is in [tools.md](../tools.md).

## Why

- A year of grades or messages returned whole would fill the model's context
  on the first call.
- Section-specific tools with named filters are used correctly more often
  than two generic `list` and `get` tools.
- A single "list the tools" entry tool was considered. Current clients
  already defer tool definitions themselves, so the server does not repeat it.

## Cost

- Text rows are not machine-readable JSON. Another program that wants the
  data should use the Python package, not the MCP tools.
- Seventeen descriptions are sent to clients that do not defer tools; each is
  kept to one or two sentences.
