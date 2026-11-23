# ADR-0001: The product is an MCP server for one self-hosted account

**Status:** accepted, 2026-11-23

## Decision

Build an MCP server that answers questions about one student account. It is
run by the account owner, locally or on their own home server. A graphical
interface and a service for many users are not part of version 1.

## Why

- The existing client, parser and models already cover most of a server; a
  user interface would be a second project.
- A hosted service would store other people's school passwords. That needs a
  security and legal design this project does not have.

## Cost

- Only people who can run Docker or `uv` can use it.
- The session and store are written for one account. They are passed as
  objects, not module globals, so a per-user lookup can be added later, but no
  multi-account code exists.
