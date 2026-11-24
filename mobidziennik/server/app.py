import argparse
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.auth.provider import ProviderTokenVerifier
from mcp.server.auth.routes import (
    build_resource_metadata_url,
    create_auth_routes,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from ..auth import ApiKeyProvider
from ..config import Settings, validate_http_settings
from ..errors import MobiError
from ..links import file_link, file_route
from . import core
from .core import mcp


def http_app(
    api_key: str,
    public_url: str,
    db: Path | str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    files_dir: Path | None = None,
) -> Starlette:
    """Streamable HTTP behind the SDK's OAuth endpoints; every /mcp and /api/v1 request needs
    a token."""
    from ..api import api  # here, not at the top: api.py imports this package

    validate_http_settings(api_key, public_url)
    provider = ApiKeyProvider(api_key, public_url, db, clock)
    # AuthSettings keeps a path-less issuer without a trailing slash; clients compare it exactly.
    urls = AuthSettings.model_validate(
        {
            "issuer_url": public_url,
            "resource_server_url": f"{public_url}/mcp",
            "validate_token_resource": False,  # this server issues tokens only for itself
        }
    )
    issuer, resource = urls.issuer_url, urls.resource_server_url
    assert resource is not None
    local = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    inner = mcp.streamable_http_app(
        # The tunnel forwards the public Host header; claude.ai may send its Origin.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[*local, urlsplit(public_url).netloc],
            allowed_origins=[*(f"http://{h}" for h in local), public_url, "https://claude.ai"],
        )
    )
    metadata = build_resource_metadata_url(resource)
    routes = [
        *create_auth_routes(
            provider,
            issuer,
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        ),
        *create_protected_resource_routes(resource_url=resource, authorization_servers=[issuer]),
        Route("/health", health),
        Route("/login", provider.login, methods=["GET", "POST"]),
        Route("/mcp", RequireAuthMiddleware(inner, [], metadata)),
        Mount("/api/v1", RequireAuthMiddleware(api, [], metadata)),
    ]
    if files_dir is not None:
        folder = files_dir

        def link_line(path: Path) -> str:
            url, until = file_link(public_url, api_key, path.name, clock())
            return (
                f"Download link, no sign-in needed, valid until {until:%Y-%m-%d %H:%M} UTC: {url}"
            )

        core.link_for = link_line  # set once, when the HTTP app is built
        # No token on this route: the signature in the link is the permission.
        routes.append(Route("/files/{name}", file_route(api_key, folder, clock)))
    backend = BearerAuthBackend(ProviderTokenVerifier(provider))

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        try:
            async with inner.router.lifespan_context(app):  # bound to `inner`'s session manager
                yield
        finally:
            provider.store.close()

    return Starlette(
        routes=routes,
        middleware=[
            Middleware(AuthenticationMiddleware, backend=backend),
            Middleware(AuthContextMiddleware),
        ],
        lifespan=lifespan,
    )


async def health(_: Request) -> JSONResponse:
    """Unauthenticated liveness probe for Docker: no account data."""
    return JSONResponse({"status": "ok", "version": version("mobi-mcp")})


def main() -> None:
    parser = argparse.ArgumentParser(description="mobiDziennik MCP server (read-only).")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
        return
    try:
        settings = Settings.from_env()
        api_key, public_url = settings.api_key or "", (settings.public_url or "").rstrip("/")
        validate_http_settings(api_key, public_url)  # before the store creates any file
    except MobiError as error:
        raise SystemExit(str(error)) from None
    app = http_app(
        api_key,
        public_url,
        settings.data_dir / "mobi.sqlite",
        files_dir=settings.data_dir / "files",
    )
    uvicorn.run(app, host=args.host, port=args.port)
