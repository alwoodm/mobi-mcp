"""OAuth provider for the HTTP transport: one API key is the only login (ADR-0004).

Clients and tokens live in the store, so a restart keeps claude.ai signed in. Only the
SHA-256 of a token or code is stored. Pending sign-ins stay in memory: a restart only
means opening the sign-in link again.
"""

import hashlib
import hmac
import logging
import math
import re
import secrets
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from .store import Store, TokenRow

logger = logging.getLogger(__name__)

CODE_LIFE = timedelta(minutes=5)
ACCESS_LIFE = timedelta(hours=1)
REFRESH_LIFE = timedelta(days=30)
PENDING_LIFE = timedelta(minutes=10)
MAX_PENDING = 50  # unauthenticated /authorize calls must not grow memory without bound
FAILURE_WINDOW = timedelta(minutes=15)
MAX_FAILURES = 5  # in total, not per client: there is one user


def same_key(given: str, api_key: str) -> bool:
    return hmac.compare_digest(given.encode(), api_key.encode())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _headers(form_target: str = "") -> dict[str, str]:
    # The browser applies form-action to the redirect after the POST, so the client's origin
    # must be allowed there too.
    return {
        "Content-Security-Policy": "default-src 'none'; base-uri 'none'; frame-ancestors 'none';"
        f" form-action 'self'{form_target}",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }


def _origin(uri: str) -> str:
    """The CSP source for a redirect URI, or "" when it does not look like a plain origin."""
    parts = urlsplit(uri)
    source = f"{parts.scheme}://{parts.netloc}" if parts.netloc else f"{parts.scheme}:"
    return (
        f" {source}"
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*:(//[A-Za-z0-9.:\[\]-]+)?", source)
        else ""
    )


@dataclass(frozen=True)
class Pending:
    client_id: str
    params: AuthorizationParams
    csrf: str
    expires: datetime


class ApiKeyProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    def __init__(
        self,
        api_key: str,
        public_url: str,
        db: Path | str,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.api_key = api_key
        self.public_url = public_url
        self.store = Store(db)  # the service's file; WAL lets both connections share it
        self.clock = clock
        self.pending: dict[str, Pending] = {}
        self.failures: deque[datetime] = deque()
        self.store.delete_expired_oauth_tokens(clock())

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        metadata = self.store.oauth_client(client_id)
        return (
            None if metadata is None else OAuthClientInformationFull.model_validate_json(metadata)
        )

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        assert client_info.client_id is not None
        self.store.save_oauth_client(
            client_info.client_id, client_info.model_dump_json(), self.clock()
        )

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        now = self.clock()
        for request_id in [k for k, p in self.pending.items() if p.expires <= now]:
            del self.pending[request_id]
        while len(self.pending) >= MAX_PENDING:
            del self.pending[next(iter(self.pending))]  # the oldest
        assert client.client_id is not None
        request_id = secrets.token_urlsafe(32)
        self.pending[request_id] = Pending(
            client.client_id, params, secrets.token_urlsafe(32), now + PENDING_LIFE
        )
        return f"{self.public_url}/login?request={request_id}"

    async def login(self, request: Request) -> Response:
        """GET shows one password field; POST checks the key and issues the code."""
        fields: Mapping[str, object] = (
            request.query_params if request.method == "GET" else await request.form()
        )
        request_id, now = str(fields.get("request", "")), self.clock()
        pending = self.pending.get(request_id)
        if pending is None or pending.expires <= now:
            self.pending.pop(request_id, None)
            return self.message(
                "This sign-in link is unknown, used or expired. Start again from your client.",
                400,
            )
        client = await self.get_client(pending.client_id)
        try:
            if client is None:
                raise InvalidRedirectUriError("client is gone")
            client.validate_redirect_uri(pending.params.redirect_uri)
        except InvalidRedirectUriError:
            del self.pending[request_id]
            return self.message(
                "This sign-in asks to return to an address the client did not register."
                " Start again from your client.",
                400,
            )
        if request.method == "GET":
            return self.page(request_id, client, pending, "")
        if not same_key(str(fields.get("csrf", "")), pending.csrf):
            return self.message(
                "This sign-in form is stale. Open the sign-in link from your client again.", 400
            )
        while self.failures and self.failures[0] <= now - FAILURE_WINDOW:
            self.failures.popleft()
        if len(self.failures) >= MAX_FAILURES:
            wait = math.ceil((self.failures[0] + FAILURE_WINDOW - now).total_seconds())
            logger.warning("Sign-in refused: too many wrong keys; locked for %d s.", wait)
            response = self.message(
                f"Too many wrong keys. Try again in {math.ceil(wait / 60)} minutes.", 429
            )
            response.headers["Retry-After"] = str(wait)
            return response
        if not same_key(str(fields.get("key", "")), self.api_key):
            self.failures.append(now)
            logger.warning(
                "Wrong key on the sign-in page (%d of %d allowed in 15 minutes).",
                len(self.failures),
                MAX_FAILURES,
            )
            return self.page(request_id, client, pending, "Wrong key. Try again.", 401)
        if self.pending.pop(request_id, None) is None:  # a parallel POST already used it
            return self.message("This sign-in link was already used.", 400)
        params, code = pending.params, secrets.token_urlsafe(32)
        self.store.delete_expired_oauth_tokens(now)
        self.store.save_oauth_token(
            _hash(code),
            TokenRow(
                "code",
                pending.client_id,
                " ".join(params.scopes or []),
                now + CODE_LIFE,
                code_challenge=params.code_challenge,
                redirect_uri=str(params.redirect_uri),
                redirect_explicit=params.redirect_uri_provided_explicitly,
                resource=params.resource,
            ),
        )
        logger.info("Signed in client %s.", pending.client_id)
        target = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        return RedirectResponse(target, 302, _headers())

    def message(self, text: str, status: int) -> HTMLResponse:
        return HTMLResponse(
            f'<!doctype html><meta charset="utf-8"><title>mobi-mcp sign-in</title>'
            f"<p>{escape(text)}</p>",
            status,
            _headers(),
        )

    def page(
        self,
        request_id: str,
        client: OAuthClientInformationFull,
        pending: Pending,
        error: str,
        status: int = 200,
    ) -> HTMLResponse:
        # Name the client and where the code goes, so a forwarded link is easy to spot.
        redirect = str(pending.params.redirect_uri)
        who = escape(client.client_name or "An unnamed client")
        where = escape(urlsplit(redirect).hostname or redirect)
        return HTMLResponse(
            f"""<!doctype html><meta charset="utf-8"><title>mobi-mcp sign-in</title>
<p>{who} wants read access to mobi-mcp. After sign-in you go back to {where}.</p>
<p>{escape(error)}</p>
<form method="post" action="/login">
<input type="hidden" name="request" value="{escape(request_id)}">
<input type="hidden" name="csrf" value="{escape(pending.csrf)}">
<label>API key <input type="password" name="key" autofocus></label>
<button>Sign in</button>
</form>""",
            status,
            _headers(_origin(redirect)),
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        row = self.store.oauth_token(_hash(authorization_code), "code", self.clock())
        if row is None or row.client_id != client.client_id or row.redirect_uri is None:
            return None
        return AuthorizationCode(
            code=authorization_code,
            scopes=row.scopes.split(),
            expires_at=row.expires_at.timestamp(),
            client_id=row.client_id,
            code_challenge=row.code_challenge or "",
            redirect_uri=row.redirect_uri,  # pyright: ignore[reportArgumentType]  # pydantic parses it
            redirect_uri_provided_explicitly=row.redirect_explicit,
            resource=row.resource,
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        # Delete first: of two parallel requests with one code, only one gets tokens.
        if not self.store.take_oauth_token(_hash(authorization_code.code), "code", self.clock()):
            raise TokenError("invalid_grant", "authorization code does not exist")
        return self.issue(authorization_code.client_id, authorization_code.scopes)

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        row = self.store.oauth_token(_hash(refresh_token), "refresh", self.clock())
        if row is None or row.client_id != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row.client_id,
            scopes=row.scopes.split(),
            expires_at=int(row.expires_at.timestamp()),
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        if not self.store.take_oauth_token(_hash(refresh_token.token), "refresh", self.clock()):
            raise TokenError("invalid_grant", "refresh token does not exist")
        return self.issue(refresh_token.client_id, scopes or refresh_token.scopes)

    def issue(self, client_id: str, scopes: list[str]) -> OAuthToken:
        now = self.clock()
        self.store.delete_expired_oauth_tokens(now)
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        scope = " ".join(scopes)
        self.store.save_oauth_token(
            _hash(refresh), TokenRow("refresh", client_id, scope, now + REFRESH_LIFE)
        )
        self.store.save_oauth_token(
            _hash(access),
            TokenRow("access", client_id, scope, now + ACCESS_LIFE, refresh_hash=_hash(refresh)),
        )
        return OAuthToken(
            access_token=access,
            expires_in=int(ACCESS_LIFE.total_seconds()),
            refresh_token=refresh,
            scope=scope or None,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        if same_key(token, self.api_key):  # command-line clients send the key itself
            return AccessToken(token="api-key", client_id="api-key", scopes=[])
        row = self.store.oauth_token(_hash(token), "access", self.clock())
        if row is None:
            return None
        return AccessToken(
            token=token,
            client_id=row.client_id,
            scopes=row.scopes.split(),
            expires_at=int(row.expires_at.timestamp()),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        self.store.delete_oauth_token(_hash(token.token))
