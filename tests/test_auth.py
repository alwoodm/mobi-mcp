import asyncio
import base64
import hashlib
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from mobidziennik import server
from mobidziennik.service import Service
from mobidziennik.store import Store
from tests.test_server import FakeSession

PUBLIC = "https://mobi.example"
KEY = "test-key-not-a-secret"
REDIRECT = "https://client.example/callback"


@pytest.fixture(autouse=True)
def fake_service(monkeypatch: pytest.MonkeyPatch) -> Any:
    store = Store(":memory:")
    service = Service(FakeSession(), store, lambda: datetime(2026, 11, 23, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(server, "service", lambda: service)
    yield
    store.close()


def run(test: Callable[[httpx2.AsyncClient], Awaitable[None]]) -> None:
    async def main() -> None:
        app = server.http_app(api_key=KEY, public_url=PUBLIC)
        transport = httpx2.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=transport, base_url=PUBLIC) as http,
        ):
            await test(http)

    asyncio.run(main())


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode().rstrip("=")


async def start_sign_in(http: httpx2.AsyncClient, challenge: str) -> tuple[dict[str, Any], str]:
    """Register a client, open /authorize, return the client and the login page URL."""
    registered = await http.post(
        "/register", json={"redirect_uris": [REDIRECT], "client_name": "Test client"}
    )
    assert registered.status_code == 201, registered.text
    client = registered.json()
    authorize = await http.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client["client_id"],
            "redirect_uri": REDIRECT,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "resource": f"{PUBLIC}/mcp",
        },
    )
    assert authorize.status_code == 302, authorize.text
    login = authorize.headers["location"]
    assert login.startswith(f"{PUBLIC}/login?")
    return client, login


async def call_tool(http: httpx2.AsyncClient, token: str) -> str:
    http.headers["Authorization"] = f"Bearer {token}"
    async with Client(streamable_http_client(f"{PUBLIC}/mcp", http_client=http)) as client:
        result = await client.call_tool("list_grades", {})
    assert not result.is_error
    return "\n".join(c.text for c in result.content)  # type: ignore[union-attr]


def test_request_without_token_gets_401_with_www_authenticate() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        response = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert response.status_code == 401
        challenge = response.headers["www-authenticate"]
        assert challenge.startswith("Bearer")
        assert f"{PUBLIC}/.well-known/oauth-protected-resource/mcp" in challenge
        metadata = await http.get("/.well-known/oauth-protected-resource/mcp")
        assert metadata.json()["authorization_servers"] == [PUBLIC]
        server_metadata = await http.get("/.well-known/oauth-authorization-server")
        assert server_metadata.json()["issuer"] == PUBLIC
        assert server_metadata.json()["code_challenge_methods_supported"] == ["S256"]

    run(test)


def test_wrong_key_on_login_issues_no_code() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        _, login = await start_sign_in(http, pkce()[1])
        page = await http.get(login)
        assert page.status_code == 200
        assert 'type="password"' in page.text
        assert "Test client" in page.text
        request_id = parse_qs(urlsplit(login).query)["request"][0]
        wrong = await http.post("/login", data={"request": request_id, "key": "wrong"})
        assert wrong.status_code == 401
        assert "location" not in wrong.headers
        assert "code=" not in wrong.text

    run(test)


def test_code_flow_with_pkce_yields_a_token_that_calls_a_tool() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        verifier, challenge = pkce()
        client, login = await start_sign_in(http, challenge)
        request_id = parse_qs(urlsplit(login).query)["request"][0]
        signed_in = await http.post("/login", data={"request": request_id, "key": KEY})
        assert signed_in.status_code == 302
        redirect = urlsplit(signed_in.headers["location"])
        assert f"{redirect.scheme}://{redirect.netloc}{redirect.path}" == REDIRECT
        query = parse_qs(redirect.query)
        assert query["state"] == ["xyz"]
        form = {
            "grant_type": "authorization_code",
            "code": query["code"][0],
            "redirect_uri": REDIRECT,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "resource": f"{PUBLIC}/mcp",
        }
        bad = await http.post("/token", data=form | {"code_verifier": pkce()[0]})
        assert bad.status_code == 400
        token = await http.post("/token", data=form | {"code_verifier": verifier})
        assert token.status_code == 200, token.text
        assert "j. polski" in await call_tool(http, token.json()["access_token"])
        reused = await http.post("/token", data=form | {"code_verifier": verifier})
        assert reused.status_code == 400

    run(test)


def test_api_key_works_as_bearer_token_and_a_wrong_one_does_not() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        assert "j. polski" in await call_tool(http, KEY)
        response = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Authorization": "Bearer wrong"},
        )
        assert response.status_code == 401

    run(test)
