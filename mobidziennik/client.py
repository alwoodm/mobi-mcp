import math
import threading
import time
from collections.abc import Callable, Mapping
from email.message import Message
from typing import Any, Self
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from .config import Settings, validate_base_url
from .errors import MobiError

MB = 1024 * 1024

# Form POSTs that only read data. Every other POST may change the account.
ALLOWED_POST_PATHS = frozenset({"/dziennik/ajaxkalendarzklasowy"})

# Request extension that marks a streamed download, so the response hook leaves the body unread.
STREAM = "mobi_stream"

LOGIN_AGAIN = (
    "The school shows the login page again right after a fresh login. "
    "Check that the account works in a browser."
)

REJECTED_LOGIN = (
    "Login rejected by the school. Check MOBI_LOGIN and MOBI_PASSWORD; "
    "this session makes no further login attempts."
)


def request(
    client: httpx.Client, origin: str, method: str, url: str, *, stream: bool = False, **kwargs: Any
) -> httpx.Response:
    """The final response; with `stream` its body is left unread and the caller closes it."""
    for _ in range(10):
        target = urlsplit(url)
        if (target.scheme, target.netloc) != (urlsplit(origin).scheme, urlsplit(origin).netloc):
            raise MobiError(
                "The school redirected outside MOBI_BASE_URL; the request was stopped. "
                "Check MOBI_BASE_URL."
            )
        extensions = {STREAM: True} if stream else {}
        response = client.send(
            client.build_request(method, url, extensions=extensions, **kwargs), stream=stream
        )
        if stream and (response.is_redirect or response.is_error):
            response.close()
        if response.is_redirect:
            if response.status_code not in (301, 302, 303) or "location" not in response.headers:
                raise MobiError(
                    "The school sent an unsupported redirect; the client needs an update."
                )
            url = urljoin(url, response.headers["location"])
            method, kwargs = "GET", {}
            continue
        response.raise_for_status()
        return response
    raise MobiError("The school redirected too many times. Check MOBI_BASE_URL.")


def login_form(html: str) -> Tag | None:
    """The login form if `html` is the login page, otherwise None."""
    field = BeautifulSoup(html, "html.parser").select_one("input[name=haslo][type=password]")
    form = field.find_parent("form") if field is not None else None
    return form if form is not None and form.select_one("input[name=login]") else None


def login(client: httpx.Client, origin: str, username: str, password: str) -> httpx.Response:
    page = request(client, origin, "GET", origin + "/")
    form = login_form(page.text)
    if form is None:
        raise MobiError("The school login form was not found. Check MOBI_BASE_URL.")
    if str(form.get("method", "get")).lower() != "post":
        raise MobiError(
            "The school login form uses an unexpected method; the client needs an update."
        )
    data = {
        str(n["name"]): str(n.get("value", "")) for n in form.select("input[type=hidden][name]")
    }
    data.update(login=username, haslo=password)
    return request(
        client,
        origin,
        "POST",
        urljoin(str(page.url), str(form.get("action", ""))),
        data=data,
        headers={"Referer": str(page.url)},
    )


def _is_login_page(response: httpx.Response, body: bytes | None = None) -> bool:
    """Whether `response` is the login page; a streamed response passes its capped `body`."""
    if "html" not in response.headers.get("content-type", "html"):
        return False
    text = response.text if body is None else body.decode(errors="replace")
    return "haslo" in text and login_form(text) is not None


class Session:
    """The one way to fetch from the school: lazy login, re-login on expiry, throttle."""

    # Limitation: synchronous and serialized, for one account. Several accounts would need
    # an async client per account.
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        validate_base_url(settings.base_url)
        self._settings = settings
        self._clock = clock
        self._sleep = sleep
        self._last_request = -math.inf
        self._lock = threading.RLock()
        self._logged_in = False
        self._rejected = False
        self.last_page = ""  # kept so a page no parser recognises can be saved
        self._client = httpx.Client(
            timeout=30,
            follow_redirects=False,
            transport=transport,
            event_hooks={"request": [self._throttle], "response": [self._stamp]},
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    @property
    def base_url(self) -> str:
        return self._settings.base_url

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        self.last_page = self._fetch("GET", path, params=params).text
        return self.last_page

    def post_form(self, path: str, data: Mapping[str, str]) -> str:
        if path not in ALLOWED_POST_PATHS:
            raise MobiError(f"POST to {path} is refused: only known read-only forms may be sent.")
        # The school's own UI sends this header with the detail POST (docs/http-reference.md).
        headers = {"X-Requested-With": "XMLHttpRequest"}
        return self._fetch("POST", path, data=data, headers=headers).text

    def get_bytes(
        self, path: str, params: Mapping[str, str] | None = None, *, max_bytes: int
    ) -> tuple[bytes, str, str | None]:
        """Content, content type and the file name from Content-Disposition, if any.
        More than `max_bytes`, declared or received, is an error and nothing is returned."""
        with self._lock:
            response, data = self._read_capped(path, params, max_bytes)
            if _is_login_page(response, data):
                self._login()
                response, data = self._read_capped(path, params, max_bytes)
                if _is_login_page(response, data):
                    raise MobiError(LOGIN_AGAIN)
        disposition = Message()
        disposition["content-disposition"] = response.headers.get("content-disposition", "")
        return data, response.headers.get("content-type", ""), disposition.get_filename()

    def _read_capped(
        self, path: str, params: Mapping[str, str] | None, max_bytes: int
    ) -> tuple[httpx.Response, bytes]:
        limit = f"the {max_bytes / MB:g} MB limit"
        response = self._fetch("GET", path, stream=True, params=params)
        try:
            declared = response.headers.get("content-length", "")
            if declared.isascii() and declared.isdigit() and int(declared) > max_bytes:
                raise MobiError(
                    f"The file is {int(declared) / MB:.1f} MB, over {limit}; it was not downloaded."
                )
            chunks: list[bytes] = []
            received = 0
            for chunk in response.iter_bytes():
                received += len(chunk)
                if received > max_bytes:
                    raise MobiError(
                        f"The file is over {limit} (more than {received / MB:.1f} MB "
                        "received); it was not saved."
                    )
                chunks.append(chunk)
        finally:
            response.close()
            self._last_request = self._clock()
        return response, b"".join(chunks)

    def _fetch(
        self, method: str, path: str, *, stream: bool = False, **kwargs: Any
    ) -> httpx.Response:
        if not path.startswith("/"):
            raise MobiError(f"Path {path!r} must start with '/'.")
        url = self._settings.base_url + path
        with self._lock:
            if not self._logged_in:
                self._login()
            response = request(
                self._client, self._settings.base_url, method, url, stream=stream, **kwargs
            )
            # A streamed body is unread here; get_bytes checks it for the login page once capped.
            if not stream and _is_login_page(response):
                self._login()
                response = request(self._client, self._settings.base_url, method, url, **kwargs)
                if _is_login_page(response):
                    raise MobiError(LOGIN_AGAIN)
            return response

    def _login(self) -> None:
        if self._rejected:
            raise MobiError(REJECTED_LOGIN)
        self._logged_in = False
        settings = self._settings
        try:
            response = login(self._client, settings.base_url, settings.login, settings.password)
        except httpx.HTTPStatusError as error:
            # A 4xx answer to the login is a refusal; retrying could lock the account. 5xx may pass.
            if error.response.is_client_error:
                self._rejected = True
                raise MobiError(REJECTED_LOGIN) from None
            raise
        if _is_login_page(response):
            self._rejected = True
            raise MobiError(REJECTED_LOGIN)
        self._logged_in = True

    def _throttle(self, _: httpx.Request) -> None:
        wait = self._last_request + self._settings.request_delay - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last_request = self._clock()

    def _stamp(self, response: httpx.Response) -> None:
        if response.request.extensions.get(STREAM):
            return  # get_bytes stamps once the streamed body is read
        response.read()  # the hook runs before the body is read; count the gap from its end
        self._last_request = self._clock()
