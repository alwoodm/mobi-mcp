import asyncio
import base64
import hashlib
import logging
import secrets
import sqlite3
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.provider import AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl
from starlette.applications import Starlette
from starlette.routing import Route

from mobidziennik import server
from mobidziennik.auth import ApiKeyProvider
from mobidziennik.errors import MobiError
from mobidziennik.server import core
from mobidziennik.service import Service
from mobidziennik.store import Store
from tests.test_server import FakeSession

PUBLIC = "https://mobi.example"
KEY = "test-key-not-a-secret-0123456789abcdef"
REDIRECT = "https://client.example/callback"


class Clock:
    """Starts at the real time: the SDK checks code and token expiry against time.time()."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(autouse=True)
def fake_service(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    store = Store(":memory:")
    service = Service(FakeSession(), store, lambda: datetime(2026, 11, 23, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(core, "service", lambda: service)
    yield
    store.close()


def run(
    test: Callable[[httpx2.AsyncClient], Awaitable[None]],
    db: Path | str = ":memory:",
    clock: Clock | None = None,
) -> None:
    async def main() -> None:
        app = server.http_app(KEY, PUBLIC, db, clock or Clock())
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


async def register(http: httpx2.AsyncClient) -> dict[str, Any]:
    registered = await http.post(
        "/register", json={"redirect_uris": [REDIRECT], "client_name": "Test client"}
    )
    assert registered.status_code == 201, registered.text
    return registered.json()


async def authorize(
    http: httpx2.AsyncClient, client: dict[str, Any], challenge: str, redirect: str = REDIRECT
) -> httpx2.Response:
    return await http.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client["client_id"],
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "resource": f"{PUBLIC}/mcp",
        },
    )


async def start_sign_in(http: httpx2.AsyncClient, challenge: str) -> tuple[dict[str, Any], str]:
    """Register a client, open /authorize, return the client and the login page URL."""
    client = await register(http)
    response = await authorize(http, client, challenge)
    assert response.status_code == 302, response.text
    login = response.headers["location"]
    assert login.startswith(f"{PUBLIC}/login?")
    return client, login


def form_of(page: httpx2.Response) -> dict[str, str]:
    """The hidden fields of the login page."""
    fields: dict[str, str] = {}
    for name in ("request", "csrf"):
        marker = f'name="{name}" value="'
        start = page.text.index(marker) + len(marker)
        fields[name] = page.text[start : page.text.index('"', start)]
    return fields


async def login(http: httpx2.AsyncClient, url: str, key: str) -> httpx2.Response:
    page = await http.get(url)
    assert page.status_code == 200, page.text
    return await http.post("/login", data=form_of(page) | {"key": key})


async def code_of(http: httpx2.AsyncClient, url: str) -> str:
    signed_in = await login(http, url, KEY)
    assert signed_in.status_code == 302, signed_in.text
    redirect = urlsplit(signed_in.headers["location"])
    assert f"{redirect.scheme}://{redirect.netloc}{redirect.path}" == REDIRECT
    query = parse_qs(redirect.query)
    assert query["state"] == ["xyz"]
    return query["code"][0]


def code_form(client: dict[str, Any], code: str, verifier: str) -> dict[str, str]:
    return {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT,
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "resource": f"{PUBLIC}/mcp",
        "code_verifier": verifier,
    }


def refresh_form(client: dict[str, Any], refresh_token: str) -> dict[str, str]:
    return {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
    }


async def sign_in(http: httpx2.AsyncClient) -> tuple[dict[str, Any], dict[str, Any], str]:
    """The full code flow: the client, the token response and the code that was used."""
    verifier, challenge = pkce()
    client, url = await start_sign_in(http, challenge)
    code = await code_of(http, url)
    token = await http.post("/token", data=code_form(client, code, verifier))
    assert token.status_code == 200, token.text
    return client, token.json(), code


async def call_tool(http: httpx2.AsyncClient, token: str) -> str:
    http.headers["Authorization"] = f"Bearer {token}"
    async with Client(streamable_http_client(f"{PUBLIC}/mcp", http_client=http)) as client:
        result = await client.call_tool("list_grades", {})
    assert not result.is_error
    return "\n".join(c.text for c in result.content)  # type: ignore[union-attr]


async def ping(http: httpx2.AsyncClient, token: str) -> int:
    response = await http.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"Authorization": f"Bearer {token}"},
    )
    return response.status_code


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
        assert server_metadata.json()["revocation_endpoint"] == f"{PUBLIC}/revoke"

    run(test)


def test_unauthenticated_request_cannot_list_tools() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        response = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert response.status_code == 401
        assert "list_grades" not in response.text

    run(test)


def test_login_page_is_locked_down() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        _, url = await start_sign_in(http, pkce()[1])
        page = await http.get(url)
        assert 'type="password"' in page.text
        assert "Test client" in page.text
        assert "client.example" in page.text
        assert page.headers["cache-control"] == "no-store"
        policy = page.headers["content-security-policy"]
        assert "default-src 'none'" in policy
        assert "frame-ancestors 'none'" in policy
        assert "form-action 'self' https://client.example" in policy
        assert "<script" not in page.text and "http" not in page.text.split("<form")[1]

    run(test)


def test_wrong_key_on_login_issues_no_code() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        _, url = await start_sign_in(http, pkce()[1])
        wrong = await login(http, url, "wrong")
        assert wrong.status_code == 401
        assert "location" not in wrong.headers
        assert "code=" not in wrong.text

    run(test)


def test_login_without_the_csrf_token_issues_no_code() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        _, url = await start_sign_in(http, pkce()[1])
        fields = form_of(await http.get(url))
        for csrf in ("", "forged"):
            response = await http.post("/login", data=fields | {"csrf": csrf, "key": KEY})
            assert response.status_code == 400
            assert "location" not in response.headers
        assert (await http.post("/login", data=fields | {"key": KEY})).status_code == 302

    run(test)


def test_pkce_verifier_mismatch_is_rejected() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        verifier, challenge = pkce()
        client, url = await start_sign_in(http, challenge)
        code = await code_of(http, url)
        bad = await http.post("/token", data=code_form(client, code, pkce()[0]))
        assert bad.status_code == 400
        assert bad.json()["error"] == "invalid_grant"
        good = await http.post("/token", data=code_form(client, code, verifier))
        assert good.status_code == 200, good.text
        assert "j. polski" in await call_tool(http, good.json()["access_token"])

    run(test)


def test_authorization_code_is_single_use_and_expires() -> None:
    clock = Clock()

    async def test(http: httpx2.AsyncClient) -> None:
        verifier, challenge = pkce()
        client, url = await start_sign_in(http, challenge)
        code = await code_of(http, url)
        assert (await http.post("/token", data=code_form(client, code, verifier))).is_success
        reused = await http.post("/token", data=code_form(client, code, verifier))
        assert reused.status_code == 400
        assert reused.json()["error"] == "invalid_grant"

        _, url = await start_sign_in(http, challenge)
        late = await code_of(http, url)
        clock.now += timedelta(minutes=5, seconds=1)
        expired = await http.post("/token", data=code_form(client, late, verifier))
        assert expired.status_code == 400
        assert expired.json()["error"] == "invalid_grant"

    run(test, clock=clock)


def test_refresh_rotates_and_old_refresh_token_fails() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        client, first, _ = await sign_in(http)
        assert first["expires_in"] == 3600
        second = await http.post("/token", data=refresh_form(client, first["refresh_token"]))
        assert second.status_code == 200, second.text
        rotated = second.json()
        assert rotated["refresh_token"] != first["refresh_token"]
        old = await http.post("/token", data=refresh_form(client, first["refresh_token"]))
        assert old.status_code == 400
        assert old.json()["error"] == "invalid_grant"
        assert await ping(http, first["access_token"]) == 401  # rotation ends the old pair
        assert "j. polski" in await call_tool(http, rotated["access_token"])
        del http.headers["Authorization"]
        again = await http.post("/token", data=refresh_form(client, rotated["refresh_token"]))
        assert again.status_code == 200

    run(test)


def test_refresh_token_expires_after_30_days() -> None:
    clock = Clock()

    async def test(http: httpx2.AsyncClient) -> None:
        client, tokens, _ = await sign_in(http)
        clock.now += timedelta(days=30, seconds=1)
        late = await http.post("/token", data=refresh_form(client, tokens["refresh_token"]))
        assert late.status_code == 400

    run(test, clock=clock)


def test_revoked_access_token_is_refused() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        client, tokens, _ = await sign_in(http)
        revoked = await http.post(
            "/revoke",
            data={
                "token": tokens["access_token"],
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
            },
        )
        assert revoked.status_code == 200, revoked.text
        assert await ping(http, tokens["access_token"]) == 401

    run(test)


def test_revoking_a_refresh_token_also_ends_its_access_token() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        client, tokens, _ = await sign_in(http)
        revoked = await http.post(
            "/revoke",
            data={
                "token": tokens["refresh_token"],
                "token_type_hint": "refresh_token",
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
            },
        )
        assert revoked.status_code == 200, revoked.text
        assert await ping(http, tokens["access_token"]) == 401
        refreshed = await http.post("/token", data=refresh_form(client, tokens["refresh_token"]))
        assert refreshed.status_code == 400

    run(test)


def test_tokens_survive_store_reopen(tmp_path: Path) -> None:
    path = tmp_path / "mobi.sqlite"
    saved: dict[str, Any] = {}

    async def first(http: httpx2.AsyncClient) -> None:
        saved["client"], saved["tokens"], _ = await sign_in(http)

    async def second(http: httpx2.AsyncClient) -> None:
        assert "j. polski" in await call_tool(http, saved["tokens"]["access_token"])
        del http.headers["Authorization"]
        refreshed = await http.post(
            "/token", data=refresh_form(saved["client"], saved["tokens"]["refresh_token"])
        )
        assert refreshed.status_code == 200, refreshed.text

    run(first, path)
    run(second, path)


def test_raw_token_is_not_in_database_file(tmp_path: Path) -> None:
    path = tmp_path / "mobi.sqlite"
    raw: list[str] = []

    async def test(http: httpx2.AsyncClient) -> None:
        client, tokens, code = await sign_in(http)
        refreshed = await http.post("/token", data=refresh_form(client, tokens["refresh_token"]))
        new = refreshed.json()
        raw.extend(
            [
                code,
                tokens["access_token"],
                tokens["refresh_token"],  # rotated away: its freed page must not keep it
                new["access_token"],
                new["refresh_token"],
            ]
        )

    run(test, path)
    files = b"".join(p.read_bytes() for p in tmp_path.iterdir() if p.name.startswith(path.name))
    for token in raw:
        assert token.encode() not in files
    # The search looked in the right place: the hash of the live refresh token is there.
    assert hashlib.sha256(raw[-1].encode()).hexdigest().encode() in files


def test_issuing_a_code_deletes_expired_rows(tmp_path: Path) -> None:
    path, clock = tmp_path / "mobi.sqlite", Clock()
    old: dict[str, str] = {}

    async def test(http: httpx2.AsyncClient) -> None:
        _, tokens, _ = await sign_in(http)
        old["hash"] = hashlib.sha256(tokens["access_token"].encode()).hexdigest()
        clock.now += timedelta(hours=1, seconds=1)
        _, url = await start_sign_in(http, pkce()[1])
        await code_of(http, url)  # issues a code and no token
        with closing(sqlite3.connect(path)) as raw:
            left = raw.execute(
                "SELECT count(*) FROM oauth_tokens WHERE token_hash = ?", (old["hash"],)
            ).fetchone()
        assert left == (0,)

    run(test, path, clock)


def test_login_rate_limit_returns_429_after_5_failures(caplog: pytest.LogCaptureFixture) -> None:
    clock = Clock()
    guess = "guess-that-must-not-be-logged"

    async def test(http: httpx2.AsyncClient) -> None:
        _, url = await start_sign_in(http, pkce()[1])
        for _ in range(5):
            assert (await login(http, url, guess)).status_code == 401
        limited = await login(http, url, KEY)  # even the right key waits
        assert limited.status_code == 429
        assert "location" not in limited.headers
        assert int(limited.headers["retry-after"]) > 0
        clock.now += timedelta(minutes=15, seconds=1)
        _, url = await start_sign_in(http, pkce()[1])  # the old link expired meanwhile
        assert (await login(http, url, KEY)).status_code == 302

    with caplog.at_level(logging.INFO):
        run(test, clock=clock)
    assert "sign-in" in caplog.text
    assert guess not in caplog.text
    assert KEY not in caplog.text


def test_redirect_to_unregistered_uri_is_refused() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        client = await register(http)
        response = await authorize(http, client, pkce()[1], "https://evil.example/callback")
        assert response.status_code == 400
        assert "location" not in response.headers

    run(test)


def test_login_rechecks_the_redirect_before_sending_the_code() -> None:
    provider = ApiKeyProvider(KEY, PUBLIC, ":memory:", Clock())
    app = Starlette(routes=[Route("/login", provider.login, methods=["GET", "POST"])])

    async def main() -> None:
        client = OAuthClientInformationFull(client_id="c1", redirect_uris=[AnyUrl(REDIRECT)])
        await provider.register_client(client)
        params = AuthorizationParams(
            state="xyz",
            scopes=None,
            code_challenge=pkce()[1],
            redirect_uri=AnyUrl("https://evil.example/callback"),
            redirect_uri_provided_explicitly=True,
        )
        url = await provider.authorize(client, params)
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url=PUBLIC) as http:
            page = await http.get(url)
            assert page.status_code == 400
            assert "did not register" in page.text
            request_id = parse_qs(urlsplit(url).query)["request"][0]
            signed_in = await http.post("/login", data={"request": request_id, "key": KEY})
        assert signed_in.status_code == 400
        assert "location" not in signed_in.headers

    asyncio.run(main())
    provider.store.close()


def test_api_key_as_bearer_is_accepted_and_wrong_key_is_401() -> None:
    async def test(http: httpx2.AsyncClient) -> None:
        assert "j. polski" in await call_tool(http, KEY)
        for wrong in ("wrong", KEY[:-1], KEY + "x"):
            response = await http.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={"Authorization": f"Bearer {wrong}"},
            )
            assert response.status_code == 401

    run(test)


@pytest.mark.parametrize(
    ("key", "public", "message"),
    [
        (None, PUBLIC, "MOBI_API_KEY"),
        ("short-key", PUBLIC, "at least 32"),
        (KEY, None, "MOBI_PUBLIC_URL"),
        (KEY, "http://mobi.example", "HTTPS"),
        (KEY, "https://mobi.example/sub", "HTTPS"),
    ],
)
def test_http_startup_refuses_short_or_missing_api_key(
    monkeypatch: pytest.MonkeyPatch, key: str | None, public: str | None, message: str
) -> None:
    env = {
        "MOBI_BASE_URL": "https://szkola.example",
        "MOBI_LOGIN": "fake-login",
        "MOBI_PASSWORD": "fake-password",
        "MOBI_API_KEY": key,
        "MOBI_PUBLIC_URL": public,
    }
    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["mobi-mcp", "--transport", "http"])
    monkeypatch.setattr(server.app.uvicorn, "run", lambda *a, **k: pytest.fail("server started"))
    with pytest.raises(SystemExit, match=message) as refused:
        server.main()
    assert KEY not in str(refused.value)
    with pytest.raises(MobiError, match=message):
        server.http_app(key or "", public or "", ":memory:")


@pytest.mark.parametrize("public", ["http://127.0.0.1:8000", "http://localhost:8000"])
def test_http_allows_plain_http_only_on_this_machine(public: str) -> None:
    server.http_app(KEY, public, ":memory:")


def test_health_is_public_and_shows_only_ok_and_version() -> None:
    async def check(http: httpx2.AsyncClient) -> None:
        response = await http.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": version("mobi-mcp")}

    run(check)
