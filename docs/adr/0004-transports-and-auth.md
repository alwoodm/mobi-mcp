# ADR-0004: stdio and HTTP; own OAuth with an API key as the login

**Status:** accepted, 2026-11-23. Spike, 2026-11-24: the SDK's OAuth endpoints
with an API-key login page pass the full code flow with PKCE in automated tests,
and claude.ai signed in and called tools through a Cloudflare tunnel.

## Decision

The same server runs over stdio (local, no authentication) and streamable
HTTP (home server behind a tunnel).

Over HTTP every request needs a bearer token:

- claude.ai gets one through OAuth. The MCP Python SDK serves the discovery,
  registration, authorize and token endpoints; this project supplies the
  provider and a login page that asks for one secret, `MOBI_API_KEY`.
- Command-line clients send `MOBI_API_KEY` as the bearer token directly.

Registered clients and issued tokens are stored hashed in SQLite.

## Why

- claude.ai custom connectors document two modes: OAuth and no sign-in. A
  static header is not documented, so the main target needs OAuth.
- The SDK already contains the OAuth endpoints, so the project code is one
  provider class and one page.
- Cloudflare Access was considered and rejected: the owner did not want it,
  and users report failures between it and claude.ai.

## Cost

- This is the most security-sensitive code in the project. The login page
  needs a constant-time comparison and a limit on attempts.
- One shared secret means one user. Multi-account needs real identities.
- If the spike fails, the fallback is the "no sign-in" mode with the secret
  in the URL path, which is weaker because URLs are logged.
