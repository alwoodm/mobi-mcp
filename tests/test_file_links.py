"""Signed download links for saved attachments."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest

from mobidziennik import server
from mobidziennik.links import LINK_DAYS, file_link
from tests.test_auth import KEY, PUBLIC

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
NAME = "0123456789abcdef-Zadanie.pdf"


class Clock:
    now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(server, "link_for", None)
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / NAME).write_bytes(b"%PDF-1.4 tiny")
    (tmp_path / "mobi.sqlite").write_bytes(b"secret")
    return folder


def get(files: Path | None, url: str, clock: Clock | None = None) -> httpx2.Response:
    async def main() -> httpx2.Response:
        app = server.http_app(KEY, PUBLIC, ":memory:", clock or Clock(), files_dir=files)
        transport = httpx2.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=transport, base_url=PUBLIC) as http,
        ):
            return await http.get(url)

    return asyncio.run(main())


def test_link_downloads_the_file_without_a_token(files: Path) -> None:
    url, until = file_link(PUBLIC, KEY, NAME, NOW)
    assert until == NOW + timedelta(days=LINK_DAYS)
    response = get(files, url)
    assert response.status_code == 200
    assert response.content == b"%PDF-1.4 tiny"
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == 'attachment; filename="Zadanie.pdf"'
    assert response.headers["x-content-type-options"] == "nosniff"


def test_link_stops_working_after_it_expires(files: Path) -> None:
    url, until = file_link(PUBLIC, KEY, NAME, NOW)
    late = Clock()
    late.now = until + timedelta(seconds=1)
    assert (get(files, url, late)).status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        lambda u: u.replace("exp=", "exp=9"),  # a later expiry
        lambda u: u[:-1] + ("0" if u[-1] != "0" else "1"),  # another signature
        lambda u: u.split("&sig=")[0],  # no signature
        lambda u: u.split("?")[0],  # no query at all
        lambda u: u.replace("&sig=", "&sig=ż"),  # not ASCII
        lambda u: u.replace(NAME, "..%2Fmobi.sqlite"),  # another file
        lambda u: u.replace(NAME, "missing.pdf"),
    ],
)
def test_changed_link_is_refused(files: Path, change) -> None:  # type: ignore[no-untyped-def]
    url, _ = file_link(PUBLIC, KEY, NAME, NOW)
    response = get(files, change(url))
    assert response.status_code == 404
    assert b"secret" not in response.content


def test_link_signed_with_another_key_is_refused(files: Path) -> None:
    url, _ = file_link(PUBLIC, "another-key-0123456789abcdef0123456789", NAME, NOW)
    assert (get(files, url)).status_code == 404


def test_a_correctly_signed_name_outside_the_folder_is_refused(files: Path) -> None:
    url, _ = file_link(PUBLIC, KEY, "..", NOW)
    assert (get(files, url)).status_code == 404


def test_no_files_route_without_a_files_folder(files: Path) -> None:
    url, _ = file_link(PUBLIC, KEY, NAME, NOW)
    assert get(None, url).status_code == 404


def test_download_attachment_returns_the_link_over_http(
    files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.http_app(KEY, PUBLIC, ":memory:", Clock(), files_dir=files)
    assert server.link_for is not None
    text = server.link_for(files / NAME)
    url = text.split()[-1]
    assert url.startswith(f"{PUBLIC}/files/{NAME}?exp=")
    assert "2026-12-01" in text and str(files) not in text
    assert get(files, url).status_code == 200
