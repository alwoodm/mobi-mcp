# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `download_attachment` returns a signed download link over HTTP, valid for 7 days, so remote
  clients and the user can get the file itself.

## [0.1.0] - 2026-11-24

### Added
- Read-only MCP server for one mobiDziennik student account (stdio and http transports).
- Read-only REST API at `/api/v1` with an OpenAPI description, behind the same bearer token.
- Docker image, Compose file and tagged releases to `ghcr.io`.
