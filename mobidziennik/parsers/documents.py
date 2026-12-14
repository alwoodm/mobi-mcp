import io
import re
import struct
import zipfile
import zlib
from typing import Any, cast
from xml.etree import ElementTree

import olefile
import pypdfium2  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image
from pypdf import PdfReader

from ..errors import MobiError

MB = 1024 * 1024
MAX_DOCX_XML = 20 * MB  # unpacked size of word/document.xml; more is refused as a zip bomb
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_UNREADABLE = "The file is not a readable {kind}; it may be damaged. Use download_attachment."


def pdf_text(data: bytes) -> str:
    """Text of every page; empty when the PDF has no text layer (a scan)."""
    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join(page.extract_text() for page in reader.pages).strip()
    except Exception:  # noqa: BLE001 - pypdf raises many types on damaged or encrypted input
        raise MobiError(_UNREADABLE.format(kind="PDF (or it is password-protected)")) from None


def docx_text(data: bytes) -> str:
    """Paragraph text from word/document.xml, one line per paragraph."""
    unreadable = MobiError(_UNREADABLE.format(kind="DOCX document"))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            member = archive.getinfo("word/document.xml")
            if member.file_size > MAX_DOCX_XML:
                raise MobiError(
                    f"The DOCX text part unpacks to {member.file_size / MB:.1f} MB, over the "
                    "20 MB limit; it was refused. Use download_attachment."
                )
            with archive.open(member) as part:
                xml = part.read(MAX_DOCX_XML + 1)  # the declared size may lie
    except KeyError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, ValueError:
        raise unreadable from None
    if len(xml) > MAX_DOCX_XML or b"<!DOCTYPE" in xml:  # Word never writes a DTD
        raise unreadable
    try:
        # Python builds expat with its own limits on entity expansion.
        root = ElementTree.fromstring(xml)  # noqa: S314
    except ElementTree.ParseError:
        raise unreadable from None
    return "\n".join(
        "".join(node.text or "" for node in paragraph.iter(f"{_W}t"))
        for paragraph in root.iter(f"{_W}p")
    ).strip()


def plain_text(data: bytes) -> str:
    """UTF-8 text; files that are not UTF-8 are read as Windows Polish (cp1250)."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1250", errors="replace")


PAGE_SCALE = 1.5  # 108 dpi: small print stays readable, a page stays well under 1 MB


def pdf_page_count(data: bytes) -> int:
    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception:  # noqa: BLE001 - pypdf raises many types on damaged or encrypted input
        raise MobiError(_UNREADABLE.format(kind="PDF (or it is password-protected)")) from None


def pdf_page_images(data: bytes, numbers: list[int]) -> list[bytes]:
    """The given pages (1 is the first) drawn as JPEG images, for content with no text layer."""
    try:
        pdf: Any = pypdfium2.PdfDocument(data)  # the library ships no type information
        try:
            images: list[bytes] = []
            for number in numbers:
                out = io.BytesIO()
                picture: Image.Image = pdf[number - 1].render(scale=PAGE_SCALE).to_pil()
                picture.convert("RGB").save(out, "JPEG", quality=80)
                images.append(out.getvalue())
            return images
        finally:
            pdf.close()
    except Exception:  # noqa: BLE001 - pdfium reports damaged input in several ways
        raise MobiError(_UNREADABLE.format(kind="PDF (or it is password-protected)")) from None


_FIELD_CODE = re.compile("\x13[^\x14\x15]*\x14?|\x15")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def doc_text(data: bytes) -> str:
    """Main text of an old Word file (.doc, Word 97 to 2003), read from its piece table."""
    unreadable = MobiError(_UNREADABLE.format(kind="DOC document"))
    try:
        # No type information either.
        opened = cast("Any", olefile.OleFileIO(io.BytesIO(data)))
        with opened as ole:
            word: bytes = ole.openstream("WordDocument").read()
            flags: int = struct.unpack_from("<H", word, 0x0A)[0]
            length: int = struct.unpack_from("<i", word, 0x4C)[0]
            start, size = struct.unpack_from("<II", word, 0x1A2)
            table: bytes = ole.openstream("1Table" if flags & 0x0200 else "0Table").read()
        clx = table[start : start + size]
        at = 0
        while clx[at] == 1:  # formatting blocks come before the piece table
            at += 3 + struct.unpack_from("<H", clx, at + 1)[0]
        if clx[at] != 2:
            raise unreadable
        pieces = clx[at + 5 : at + 5 + struct.unpack_from("<I", clx, at + 1)[0]]
        count = (len(pieces) - 4) // 12
        bounds = struct.unpack_from(f"<{count + 1}I", pieces, 0)
        parts: list[str] = []
        for n in range(count):
            first, last = bounds[n], min(bounds[n + 1], length)
            if last <= first:
                continue
            where = struct.unpack_from("<I", pieces, 4 * (count + 1) + 8 * n + 2)[0]
            if where & 0x40000000:  # one byte per character
                offset = (where & 0x3FFFFFFF) // 2
                parts.append(word[offset : offset + last - first].decode("cp1252", "replace"))
            else:
                parts.append(
                    word[where : where + 2 * (last - first)].decode("utf-16-le", "replace")
                )
    except OSError, struct.error, IndexError, ValueError:
        raise unreadable from None
    text = _FIELD_CODE.sub("", "".join(parts)).replace("\x07", "\t").replace("\r", "\n")
    return _CONTROL.sub("", text).strip()
