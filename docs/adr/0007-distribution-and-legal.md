# ADR-0007: Docker image, SemVer, private repository, disclaimer

**Status:** accepted, 2026-11-23

## Decision

- The default way to run the server is a Docker image, built for x86-64 and
  ARM64 and published to GitHub Container Registry on each git tag.
- Versions follow SemVer, with a `CHANGELOG.md`. A changed tool name or
  removed filter is a breaking change.
- Local stdio use runs from the repository with `uv`. No PyPI package yet.
- The repository stays private until version 1 works.
- The README and the `get_context` tool carry a disclaimer: unofficial, not
  affiliated with WizjaNet, educational, for the user's own account only.
- If the repository is published: MIT licence, and the fixtures are checked
  again for personal data first.

## Why

- A home server already runs Docker, and an image pins Python and every
  dependency.
- Users are Polish students, so the setup guide is in Polish; a short English
  overview exists for other readers.

## Cost

- The disclaimer does not change what the school's or the vendor's terms
  allow. Those terms have not been reviewed.
- Fixtures stay in git history. Anything personal committed by mistake
  requires a history rewrite before publication.
