import hashlib
import mimetypes
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx

from ..errors import MobiError
from ..models import Attachment
from ..parsers.documents import (
    doc_text,
    docx_text,
    pdf_page_count,
    pdf_page_images,
    pdf_text,
    plain_text,
)
from .core import ServiceCore

MB = 1024 * 1024
MAX_FILE_BYTES = 25 * MB
MAX_IMAGE_BYTES = 5 * MB  # larger images return metadata only
IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
TEXT_TYPES = frozenset({"text/plain", "text/csv", "text/markdown"})
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOC_TYPE = "application/msword"
MAX_PAGE_IMAGES = 5  # pages drawn per call; each is one image for the model to read
NOT_A_FILE = (
    "The school sent a web page instead of the file (a login or error page); nothing was "
    "saved. Open the message or task again with refresh=true, then retry."
)


def safe_name(name: str) -> str:
    """The base name of an untrusted file name, only [A-Za-z0-9._-], never hidden or empty."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)[-120:].lstrip(".") or "file"


class AttachmentsMixin(ServiceCore):
    def attachment(self, id: str) -> Attachment:
        """The registered attachment `id`; its source_ref holds the relative link."""
        payload = self._store.record("attachments", id)
        if payload is None:
            raise MobiError(
                f"No such attachment {id!r}. Call get_message, get_homework or list_files first; "
                "they list the attachment IDs."
            )
        return Attachment.model_validate_json(payload)

    def _saved_path(self, file: Attachment) -> Path:
        path = self._files / f"{(file.sha256 or '')[:16]}-{safe_name(file.filename)}"
        if path.resolve().parent != self._files.resolve():  # safe_name makes this unreachable
            raise MobiError("The attachment name would leave the files folder; it was refused.")
        return path

    def attachment_bytes(self, id: str) -> tuple[Path, Attachment]:
        """Save attachment `id` under the files folder once; its path and its updated record
        with the exact size, media type and SHA-256."""
        file = self.attachment(id)
        if file.download_status == "downloaded" and file.sha256:
            path = self._saved_path(file)
            if path.is_file():
                return path, file
        if file.source_ref is None:
            raise MobiError(f"Attachment {id!r} has no download link. Open its message again.")
        link = urlsplit(file.source_ref.source_key)
        try:
            data, content_type, name = self._session.get_bytes(
                link.path,
                dict(parse_qsl(link.query, keep_blank_values=True)),
                max_bytes=MAX_FILE_BYTES,
            )
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            # The messages never name the link: it stays inside the server.
            if isinstance(error, httpx.HTTPStatusError) and error.response.is_client_error:
                raise MobiError(
                    f"The school no longer serves attachment {id!r} "
                    f"(HTTP {error.response.status_code}). Open its message, task or list_files "
                    "again with refresh=true, then retry."
                ) from None
            raise MobiError("The school server cannot be reached. Try again later.") from None
        media_type = content_type.split(";")[0].strip().lower()
        head = data.lstrip().removeprefix(b"\xef\xbb\xbf").lstrip()[:15].lower()
        if "html" in media_type or head.startswith((b"<!doctype", b"<html")):
            raise MobiError(NOT_A_FILE)
        filename = name or file.filename
        if media_type in ("", "application/octet-stream"):
            media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        file = file.model_copy(
            update={
                "filename": filename,
                "media_type": media_type,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "download_status": "downloaded",
            }
        )
        path = self._saved_path(file)
        if not path.is_file():
            self._files.mkdir(mode=0o700, parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")  # a crash never leaves a short file
            part.unlink(missing_ok=True)
            part.touch(mode=0o600)
            part.write_bytes(data)
            part.replace(path)
        self._store.upsert_records("attachments", {id: file.model_dump_json()}, self._clock())
        return path, file

    def attachment_pages(self, id: str, first: int) -> tuple[list[bytes], int]:
        """Up to MAX_PAGE_IMAGES pages of a PDF from page `first`, as images, and the page count."""
        path, file = self.attachment_bytes(id)
        if file.media_type != "application/pdf":
            raise MobiError("Only a PDF has pages to show as images. Remove page.")
        data = path.read_bytes()
        total = pdf_page_count(data)
        if not 1 <= first <= total:
            raise MobiError(f"The PDF has {total} pages; page must be from 1 to {total}.")
        numbers = list(range(first, min(first + MAX_PAGE_IMAGES, total + 1)))
        return pdf_page_images(data, numbers), total

    def attachment_content(self, id: str) -> tuple[Path, Attachment, str | bytes | None]:
        """The saved file, its record and what can be shown of it: the text of a PDF, DOCX or
        plain text file, the bytes of an image up to 5 MB, otherwise None."""
        path, file = self.attachment_bytes(id)
        kind = file.media_type or ""
        if kind == "application/pdf":
            return path, file, pdf_text(path.read_bytes())
        if kind == DOCX_TYPE:
            return path, file, docx_text(path.read_bytes())
        if kind == DOC_TYPE:
            return path, file, doc_text(path.read_bytes())
        if kind in TEXT_TYPES:
            return path, file, plain_text(path.read_bytes())
        if kind in IMAGE_TYPES and (file.size_bytes or 0) <= MAX_IMAGE_BYTES:
            return path, file, path.read_bytes()
        return path, file, None
