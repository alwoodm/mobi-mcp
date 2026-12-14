import asyncio
import base64
import io
import re
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client
from pypdf import PdfWriter

from mobidziennik import server
from mobidziennik.models import Attachment, SourceRef
from mobidziennik.server import core
from mobidziennik.service import Service
from mobidziennik.store import Store
from tests.test_session import FakeSchool, session_for

LINK = "/dziennik/bazaplikow"
ID = "att:library:5:0"
MB = 1024 * 1024


class FileSchool(FakeSchool):
    """FakeSchool that answers the library download link with `self.file()`."""

    def __init__(self) -> None:
        super().__init__()
        self.file: Callable[[], httpx.Response] = lambda: httpx.Response(404)
        self.downloads = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        logged_in = f"sid={self.valid_cookie}" in request.headers.get("cookie", "")
        if request.url.path == LINK and logged_in:
            self.downloads += 1
            return self.file()
        return super().__call__(request)

    def serve(
        self, content: Any, content_type: str, name: str = "plik.bin", **headers: str
    ) -> None:
        self.file = lambda: httpx.Response(
            200,
            content=content,
            headers={
                "content-type": content_type,
                "content-disposition": f'attachment; filename="{name}"',
                **headers,
            },
        )


@pytest.fixture
def school() -> FileSchool:
    return FileSchool()


@pytest.fixture
def files(tmp_path: Path) -> Path:
    return tmp_path / "data" / "files"


@pytest.fixture(autouse=True)
def service(school: FileSchool, files: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Service]:
    store = Store(":memory:")
    clock = lambda: datetime(2026, 11, 23, 8, 0, tzinfo=UTC)  # noqa: E731
    service = Service(session_for(school), store, clock, files_dir=files)
    link = SourceRef(
        origin="mobidziennik",
        namespace="file_library",
        scope_key="library",
        source_key=f"{LINK}?pobierz=5",
    )
    service.register_attachments("library", "5", [Attachment(filename="Plik", source_ref=link)])
    monkeypatch.setattr(core, "service", lambda: service)
    yield service
    store.close()


def call(tool: str, **arguments: Any) -> tuple[bool, list[Any]]:
    async def run() -> tuple[bool, list[Any]]:
        async with Client(server.mcp) as client:
            result = await client.call_tool(tool, {"id": ID, **arguments})
            return bool(result.is_error), list(result.content)

    return asyncio.run(run())


def text_of(content: list[Any]) -> str:
    return "\n".join(c.text for c in content if c.type == "text")


def pdf_with_text(text: str) -> bytes:
    """A one-page PDF with `text` in the standard Helvetica font."""
    body = f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return out


def docx(document_xml: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document_xml)
    return buffer.getvalue()


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def test_download_saves_once_and_reuses_file(school: FileSchool, files: Path) -> None:
    school.serve(b"%PDF-1.4 tiny", "application/pdf", "Zadanie.pdf")
    error, content = call("download_attachment")
    assert not error, text_of(content)
    saved = list(files.iterdir())
    assert len(saved) == 1 and saved[0].name.endswith("-Zadanie.pdf")
    assert saved[0].read_bytes() == b"%PDF-1.4 tiny"
    assert saved[0].stat().st_mode & 0o077 == 0
    text = text_of(content)
    assert str(saved[0].resolve()) in text
    assert "13 B" in text and "application/pdf" in text
    assert LINK not in text and "pobierz" not in text
    error, again = call("download_attachment")
    assert not error and text_of(again) == text
    assert school.downloads == 1
    assert list(files.iterdir()) == saved


@pytest.mark.parametrize("name", ["../../etc/passwd", "..\\..\\evil.txt", "..", "a/./.hidden"])
def test_path_traversal_name_is_neutralised(
    school: FileSchool, files: Path, tmp_path: Path, name: str
) -> None:
    school.serve(b"hello", "text/plain", name)
    error, content = call("download_attachment")
    assert not error, text_of(content)
    (saved,) = files.iterdir()
    assert saved.parent == files
    assert not saved.name.split("-", 1)[1].startswith(".")
    assert re.fullmatch(r"[A-Za-z0-9._-]+", saved.name)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [saved]


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"<!DOCTYPE html><html><body>Blad</body></html>", "text/html; charset=utf-8"),
        (b"\n  <html><body>Blad</body></html>", "application/octet-stream"),
        (b"\xef\xbb\xbf<!DOCTYPE html><html></html>", "application/octet-stream"),
    ],
)
def test_html_response_is_rejected_as_not_a_file(
    school: FileSchool, files: Path, body: bytes, content_type: str
) -> None:
    school.serve(body, content_type, "plik.pdf")
    error, content = call("download_attachment")
    assert error
    assert "web page instead of the file" in text_of(content)
    assert not files.exists() or not any(files.iterdir())


def test_size_cap_is_enforced_while_streaming(school: FileSchool, files: Path) -> None:
    sent: list[int] = []

    def endless() -> Iterator[bytes]:
        while True:
            sent.append(1)
            yield b"\0" * MB

    school.serve(endless(), "application/pdf", "big.pdf")
    error, content = call("download_attachment")
    assert error
    assert "25 MB" in text_of(content)
    assert len(sent) <= 27  # stopped right after the cap, not read to the end
    assert not files.exists() or not any(files.iterdir())


def test_size_cap_holds_without_a_content_type(school: FileSchool, files: Path) -> None:
    sent: list[int] = []

    def endless() -> Iterator[bytes]:
        while True:
            sent.append(1)
            yield b"\0" * MB

    school.file = lambda: httpx.Response(200, content=endless())
    error, content = call("download_attachment")
    assert error
    assert "25 MB" in text_of(content)
    assert len(sent) <= 27
    assert not files.exists() or not any(files.iterdir())


@pytest.mark.parametrize(
    ("status", "message"),
    [(404, "no longer serves attachment"), (500, "cannot be reached")],
)
def test_download_http_error_says_what_to_do(
    school: FileSchool, files: Path, status: int, message: str
) -> None:
    school.file = lambda: httpx.Response(status)
    error, content = call("download_attachment")
    assert error
    assert message in text_of(content)
    assert LINK not in text_of(content)
    assert not files.exists() or not any(files.iterdir())


def test_download_relogins_when_the_session_expired(school: FileSchool) -> None:
    school.serve(b"hello", "text/plain", "a.txt")
    school.file = lambda: httpx.Response(200, html="<p>unused</p>")
    error, _ = call("download_attachment")  # logs in; the HTML answer is refused
    assert error and school.logins == 1
    school.serve(b"hello", "text/plain", "a.txt")
    school.expire()  # the next download link answers with the login page
    error, content = call("download_attachment")
    assert not error, text_of(content)
    assert school.logins == 2


def test_size_cap_is_checked_from_the_header(school: FileSchool, files: Path) -> None:
    school.serve(b"tiny", "application/pdf", "big.pdf", **{"content-length": str(30 * MB)})
    error, content = call("download_attachment")
    assert error
    assert "30.0 MB" in text_of(content) and "25 MB" in text_of(content)
    assert not files.exists() or not any(files.iterdir())


def test_read_pdf_returns_text(school: FileSchool) -> None:
    school.serve(pdf_with_text("Sprawdzian z fizyki"), "application/pdf", "s.pdf")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    assert "Sprawdzian z fizyki" in text_of(content)
    assert all(c.type == "text" for c in content)


def test_pdf_without_text_is_probably_a_scan(school: FileSchool) -> None:
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    buffer = io.BytesIO()
    writer.write(buffer)
    school.serve(buffer.getvalue(), "application/pdf", "skan.pdf")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    assert "Pages 1 to 1 of 1, as images." in text_of(content)
    [image] = [c for c in content if c.type == "image"]
    assert image.mime_type == "image/jpeg" and base64.b64decode(image.data)[:2] == b"\xff\xd8"


def test_pdf_pages_come_as_images_on_request(school: FileSchool) -> None:
    school.serve(pdf_with_text("Sprawdzian z fizyki"), "application/pdf", "s.pdf")
    error, content = call("read_attachment", page=1)
    assert not error, text_of(content)
    assert [c.type for c in content] == ["text", "image"]
    error, content = call("read_attachment", page=2)
    assert error and "page must be from 1 to 1" in text_of(content)


def test_read_old_word_file_returns_text(school: FileSchool) -> None:
    data = (Path(__file__).parent / "fixtures" / "files" / "sample.doc").read_bytes()
    school.serve(data, "application/msword", "zadanie.doc")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    text = text_of(content)
    assert "Zadanie 1. Oblicz pole trójkąta." in text and "Zażółć gęślą jaźń." in text
    assert "Second plain line." in text


def test_damaged_old_word_file_is_refused_with_a_hint(school: FileSchool) -> None:
    school.serve(b"\xd0\xcf\x11\xe0 not a document", "application/msword", "x.doc")
    error, content = call("read_attachment")
    assert error and "not a readable DOC document" in text_of(content)


def test_read_docx_returns_text(school: FileSchool) -> None:
    xml = (
        f'<w:document xmlns:w="{W}"><w:body>'
        "<w:p><w:r><w:t>Zadanie </w:t></w:r><w:r><w:t>pierwsze</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Drugi akapit</w:t></w:r></w:p>"
        "</w:body></w:document>"
    ).encode()
    # Served as a generic binary: the type comes from the file name.
    school.serve(docx(xml), "application/octet-stream", "zadanie.docx")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    assert "Zadanie pierwsze\nDrugi akapit" in text_of(content)


def test_docx_zip_bomb_member_is_refused(school: FileSchool) -> None:
    school.serve(docx(b" " * (21 * MB)), "application/octet-stream", "bomba.docx")
    error, content = call("read_attachment")
    assert error
    assert "20 MB" in text_of(content)


def test_read_image_returns_image_block(school: FileSchool) -> None:
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
    school.serve(png, "image/png", "tablica.png")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    (image,) = [c for c in content if c.type == "image"]
    assert image.mime_type == "image/png"
    assert base64.b64decode(image.data) == png
    assert "tablica.png" in text_of(content)


def test_large_image_returns_metadata_only(school: FileSchool) -> None:
    school.serve(b"\xff\xd8\xff" + b"\0" * (5 * MB), "image/jpeg", "duze.jpg")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    assert all(c.type == "text" for c in content)
    assert "download_attachment" in text_of(content)


def test_read_unknown_type_returns_metadata_only(school: FileSchool) -> None:
    school.serve(b"PK\x03\x04secret-bytes", "application/zip", "paczka.zip")
    error, content = call("read_attachment")
    assert not error, text_of(content)
    assert all(c.type == "text" for c in content)
    text = text_of(content)
    assert "paczka.zip" in text and "application/zip" in text and "download_attachment" in text
    assert "secret-bytes" not in text and LINK not in text


def test_text_is_truncated_with_notice(school: FileSchool) -> None:
    school.serve("ż".encode() + b"a" * 99, "text/plain; charset=utf-8", "notatka.txt")
    error, content = call("read_attachment", max_chars=10)
    assert not error, text_of(content)
    text = text_of(content)
    assert "żaaaaaaaaa\n… truncated, 90 more characters. Raise max_chars." in text


def test_unknown_id_says_where_ids_come_from() -> None:
    for tool in ("download_attachment", "read_attachment"):
        error, content = call(tool, id="att:message:nope:0")
        assert error
        text = text_of(content)
        assert "get_message" in text and "get_homework" in text and "list_files" in text
