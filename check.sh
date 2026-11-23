#!/bin/sh
# One command for every check; CI runs exactly this.
set -eu
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q
