import io
import zipfile
import zlib
from xml.etree import ElementTree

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
