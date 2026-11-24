# ADR-0007: Docker image, SemVer, MIT licence, disclaimer

**Status:** accepted, 2026-11-23

## Decision

- The default way to run the server is a Docker image, built for x86-64 and
  ARM64 and published to GitHub Container Registry on each git tag.
- Versions follow SemVer, with a `CHANGELOG.md`. A changed tool name or
  removed filter is a breaking change.
- Local stdio use runs from the repository with `uv`. No PyPI package yet.
- The code is published under the MIT licence.
- The README and the `get_context` tool carry a disclaimer: unofficial, not
  affiliated with WizjaNet, educational, for the user's own account only.

## Why

- A home server already runs Docker, and an image pins Python and every
  dependency.
- Users are Polish students, so the setup guide is in Polish; a short English
  overview exists for other readers.

## Cost

- The disclaimer does not change what the school's or the vendor's terms
  allow. Those terms have not been reviewed.
- Test pages in `tests/fixtures/` come from a real account. A sanitizer
  replaces every name, message and number before they are committed.
