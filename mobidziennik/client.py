"""HTTP session for one mobiDziennik account, locked to the school origin."""

import math
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.message import Message
from typing import Any, Self
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from .config import Settings, validate_base_url
from .errors import MobiError
from .models import GradesResponse
from .parser import parse_grades

# Form POSTs that only read data. Every other POST may change the account.
ALLOWED_POST_PATHS = frozenset({"/dziennik/ajaxkalendarzklasowy"})

REJECTED_LOGIN = (
    "Login rejected by the school. Check MOBI_LOGIN and MOBI_PASSWORD; "
    "this session makes no further login attempts."
)


def request(
    client: httpx.Client, origin: str, method: str, url: str, **kwargs: Any
) -> httpx.Response:
    for _ in range(10):
        target = urlsplit(url)
        if (target.scheme, target.netloc) != (urlsplit(origin).scheme, urlsplit(origin).netloc):
            raise MobiError("Przekierowanie poza skonfigurowaną szkołę; przerwano.")
        response = client.request(method, url, **kwargs)
        if response.is_redirect:
            if response.status_code not in (301, 302, 303) or "location" not in response.headers:
                raise MobiError("Nieobsługiwane przekierowanie.")
            url = urljoin(url, response.headers["location"])
            method, kwargs = "GET", {}
            continue
        response.raise_for_status()
        return response
    raise MobiError("Zbyt wiele przekierowań.")


def login_form(html: str) -> Tag | None:
    """The login form if `html` is the login page, otherwise None."""
    field = BeautifulSoup(html, "html.parser").select_one("input[name=haslo][type=password]")
    form = field.find_parent("form") if field is not None else None
    return form if form is not None and form.select_one("input[name=login]") else None


def login(client: httpx.Client, origin: str, username: str, password: str) -> httpx.Response:
    page = request(client, origin, "GET", origin + "/")
    form = login_form(page.text)
    if form is None:
        raise MobiError("Nie rozpoznano formularza logowania.")
    if str(form.get("method", "get")).lower() != "post":
        raise MobiError("Nieoczekiwana metoda formularza logowania.")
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


def _is_login_page(response: httpx.Response) -> bool:
    if "html" not in response.headers.get("content-type", "html"):
        return False
    return "haslo" in response.text and login_form(response.text) is not None


class Session:
    """The one way to fetch from the school: lazy login, re-login on expiry, throttle."""

    # shortcut: synchronous and serialized, one account; switch to an async client per account for multi-user.  # noqa: E501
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
        self._lock = threading.Lock()
        self._logged_in = False
        self._rejected = False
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

    def get(self, path: str, params: Mapping[str, str] | None = None) -> str:
        return self._fetch("GET", path, params=params).text

    def post_form(self, path: str, data: Mapping[str, str]) -> str:
        if path not in ALLOWED_POST_PATHS:
            raise MobiError(f"POST to {path} is refused: only known read-only forms may be sent.")
        return self._fetch("POST", path, data=data).text

    def get_bytes(
        self, path: str, params: Mapping[str, str] | None = None
    ) -> tuple[bytes, str, str | None]:
        """Content, content type and the file name from Content-Disposition, if any."""
        response = self._fetch("GET", path, params=params)
        disposition = Message()
        disposition["content-disposition"] = response.headers.get("content-disposition", "")
        return (
            response.content,
            response.headers.get("content-type", ""),
            disposition.get_filename(),
        )

    def _fetch(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not path.startswith("/"):
            raise MobiError(f"Path {path!r} must start with '/'.")
        url = self._settings.base_url + path
        with self._lock:
            if not self._logged_in:
                self._login()
            response = request(self._client, self._settings.base_url, method, url, **kwargs)
            if _is_login_page(response):
                self._login()
                response = request(self._client, self._settings.base_url, method, url, **kwargs)
                if _is_login_page(response):
                    raise MobiError(
                        "The school shows the login page again right after a fresh login. "
                        "Check that the account works in a browser."
                    )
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
        response.read()  # the hook runs before the body is read; count the gap from its end
        self._last_request = self._clock()


def get_grades(origin: str, username: str, password: str) -> GradesResponse:
    """Fetch current grades; owns and closes its in-memory HTTP session."""
    with Session(Settings(base_url=origin, login=username, password=password)) as session:
        grades = parse_grades(session.get("/mobile/oceny"))
    return GradesResponse(source=origin, observed_at=datetime.now(UTC), grades=grades)
