"""OAuth provider for the HTTP transport: one API key is the only login.

shortcut: everything is in memory, so a restart signs every client out; T18 stores it in SQLite.
"""

import hmac
import secrets
import time
from html import escape
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

ACCESS_SECONDS = 3600
CODE_SECONDS = 300
PAGE_HEADERS = {"Content-Security-Policy": "frame-ancestors 'none'", "Cache-Control": "no-store"}


def same_key(given: str, api_key: str) -> bool:
    return hmac.compare_digest(given.encode(), api_key.encode())


class ApiKeyProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    def __init__(self, api_key: str, public_url: str) -> None:
        self.api_key = api_key
        self.public_url = public_url
        self.clients: dict[str, OAuthClientInformationFull] = {}
        # shortcut: pending sign-ins never expire, fine for one user; T18 adds a limit.
        self.pending: dict[str, tuple[OAuthClientInformationFull, AuthorizationParams]] = {}
        self.codes: dict[str, AuthorizationCode] = {}
        self.access: dict[str, AccessToken] = {}
        self.refresh: dict[str, RefreshToken] = {}

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        assert client_info.client_id is not None
        self.clients[client_info.client_id] = client_info

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        request_id = secrets.token_urlsafe(32)
        self.pending[request_id] = (client, params)
        return f"{self.public_url}/login?request={request_id}"

    async def login(self, request: Request) -> Response:
        """GET shows one password field; POST checks the key and issues the code."""
        fields = request.query_params if request.method == "GET" else await request.form()
        request_id, key = str(fields.get("request", "")), str(fields.get("key", ""))
        if request_id not in self.pending:
            return HTMLResponse(
                "<p>This sign-in link is unknown or used. Start again from your client.</p>",
                400,
                PAGE_HEADERS,
            )
        client, params = self.pending[request_id]
        if request.method == "GET":
            return self.page(request_id, client, params, "")
        if not same_key(key, self.api_key):
            return self.page(request_id, client, params, "Wrong key. Try again.", 401)
        del self.pending[request_id]
        code = secrets.token_urlsafe(32)
        assert client.client_id is not None
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + CODE_SECONDS,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
        )
        target = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        return RedirectResponse(target, 302, PAGE_HEADERS)

    def page(
        self,
        request_id: str,
        client: OAuthClientInformationFull,
        params: AuthorizationParams,
        error: str,
        status: int = 200,
    ) -> HTMLResponse:
        # Name the client and where the code goes, so a forwarded link is easy to spot.
        who = escape(client.client_name or "An unnamed client")
        where = escape(urlsplit(str(params.redirect_uri)).hostname or "")
        return HTMLResponse(
            f"""<!doctype html><meta charset="utf-8"><title>mobi-mcp sign-in</title>
<p>{who} wants read access to mobi-mcp. After sign-in you go back to {where}.</p>
<p>{escape(error)}</p>
<form method="post" action="/login">
<input type="hidden" name="request" value="{escape(request_id)}">
<label>API key <input type="password" name="key" autofocus></label>
<button>Sign in</button>
</form>""",
            status,
            PAGE_HEADERS,
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        code = self.codes.get(authorization_code)
        return code if code and code.client_id == client.client_id else None

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        del self.codes[authorization_code.code]
        return self.issue(authorization_code.client_id, authorization_code.scopes)

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        token = self.refresh.get(refresh_token)
        return token if token and token.client_id == client.client_id else None

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        del self.refresh[refresh_token.token]
        return self.issue(refresh_token.client_id, scopes or refresh_token.scopes)

    def issue(self, client_id: str, scopes: list[str]) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        expires = int(time.time()) + ACCESS_SECONDS
        self.access[access] = AccessToken(
            token=access, client_id=client_id, scopes=scopes, expires_at=expires
        )
        self.refresh[refresh] = RefreshToken(token=refresh, client_id=client_id, scopes=scopes)
        return OAuthToken(
            access_token=access,
            expires_in=ACCESS_SECONDS,
            refresh_token=refresh,
            scope=" ".join(scopes) or None,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        if same_key(token, self.api_key):  # command-line clients send the key itself
            return AccessToken(token="api-key", client_id="api-key", scopes=[])
        return self.access.get(token)  # the SDK's bearer check rejects expired tokens

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        self.access.pop(token.token, None)
        self.refresh.pop(token.token, None)
