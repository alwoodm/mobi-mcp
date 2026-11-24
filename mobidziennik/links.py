"""Signed, expiring download links for saved attachments (HTTP transport only)."""

import hashlib
import hmac
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse, PlainTextResponse, Response

LINK_DAYS = 7  # long enough to sit in a calendar entry until the lesson


def signature(api_key: str, name: str, expires: int) -> str:
    message = f"file-link:{name}:{expires}".encode()
    return hmac.new(api_key.encode(), message, hashlib.sha256).hexdigest()


def file_link(public_url: str, api_key: str, name: str, now: datetime) -> tuple[str, datetime]:
    """A link to the saved file `name` that works without sign-in until the returned time.
    Changing MOBI_API_KEY cancels every link."""
    until = now + timedelta(days=LINK_DAYS)
    expires = int(until.timestamp())
    sig = signature(api_key, name, expires)
    return f"{public_url}/files/{name}?exp={expires}&sig={sig}", until


def file_route(
    api_key: str, files_dir: Path, clock: Callable[[], datetime]
) -> Callable[[Request], Awaitable[Response]]:
    async def download(request: Request) -> Response:
        name = request.path_params["name"]
        expires = request.query_params.get("exp", "")
        sig = request.query_params.get("sig", "")
        valid = (
            expires.isascii()
            and expires.isdigit()
            and hmac.compare_digest(sig.encode(), signature(api_key, name, int(expires)).encode())
            and int(expires) >= clock().timestamp()
        )
        path = files_dir / name
        # The signature covers the name, so a signed name is one this server saved itself.
        if not valid or path.resolve().parent != files_dir.resolve() or not path.is_file():
            return PlainTextResponse("This link is wrong or has expired.", status_code=404)
        return FileResponse(
            path,
            filename=name.split("-", 1)[-1],  # without the hash prefix
            # Never the stored type: a school file must not render as a page on this origin.
            media_type="application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        )

    return download
