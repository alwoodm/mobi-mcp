# Security

## Reporting a problem

Report a vulnerability privately through
[GitHub security advisories](https://github.com/alwoodm/mobi-mcp/security/advisories/new).
Do not open a public issue for it, and never include a password, an API key
or data from a school account.

Only the latest release gets fixes.

## What the server protects

- The school password and `MOBI_API_KEY` are read from the environment and are
  never logged, stored or returned.
- OAuth tokens are stored as SHA-256 hashes.
- Requests go only to the school address in `MOBI_BASE_URL`; redirects to
  another origin are refused.
- The server only reads. The operations it never calls are listed in
  [docs/http-reference.md](docs/http-reference.md).

## Known limits

- After 5 wrong keys on the login page, OAuth sign-in pauses for 15 minutes
  for everyone, because the server has one user. Anyone who can reach the
  login page can trigger this. The `Authorization: Bearer` header is not
  affected.
- A download link from `download_attachment` works without sign-in for 7 days.
  Treat it like a password to that file. Changing `MOBI_API_KEY` cancels all
  links.
- Put the server behind HTTPS. It does not terminate TLS itself.
