from typing import Annotated

from mcp.server.mcpserver import Image
from pydantic import Field

from .. import render
from ..models import Attachment
from ..service import Cached
from . import core
from .core import READ_ONLY, Limit, Refresh, mcp, school_errors


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def list_files(
    query: Annotated[
        str | None, Field(description="Text the file name contains, any letter case.")
    ] = None,
    limit: Limit = render.DEFAULT_LIMIT,
    refresh: Refresh = False,
) -> str:
    """List files (baza plików): the school library plus attachments of messages and homework
    you have already opened, with an ID, name, size and where each is attached."""
    limit = render.clamp_limit(limit)
    matching, fetched_at, stale = find_files(query, refresh)
    lines = [render.file_line(i, f) for i, f in matching[:limit]]
    return render.rows(lines, len(matching), limit, fetched_at, stale)


def find_files(query: str | None, refresh: bool) -> Cached[tuple[str, Attachment]]:
    """`att:` ID and file: the attachments opened so far, then the library in page order."""
    (library, fetched_at, stale), opened = core.service().files(refresh)
    needle = (query or "").casefold()
    matching = [(i, f) for i, f in [*opened.items(), *library] if needle in f.filename.casefold()]
    return matching, fetched_at, stale


AttachmentId = Annotated[
    str, Field(description="Attachment ID (att:…) from get_message, get_homework or list_files.")
]


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def download_attachment(id: AttachmentId) -> str:
    """Download one attachment (załącznik) and return its size, content type and where to get
    it: over HTTP a download link that works without sign-in for 7 days (give it to the user,
    or fetch it yourself), over stdio the local path. A file downloaded before is reused."""
    path, file = core.service().attachment_bytes(id)
    where = core.link_for(path) if core.link_for else f"Saved to {path.resolve()}"
    return f"{render.attachment_line(id, file)}\n{where}"


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@school_errors
def read_attachment(
    id: AttachmentId,
    max_chars: Annotated[int, Field(ge=1, description="Longest text to return.")] = 8000,
) -> str | list[str | Image]:
    """Read one attachment (załącznik): the text of a PDF, DOCX, plain text, CSV or Markdown
    file, or the image itself for PNG, JPEG, GIF and WebP up to 5 MB. Other types return
    metadata only."""
    _, file, content = core.service().attachment_content(id)
    header = render.attachment_line(id, file)
    if isinstance(content, bytes):
        return [header, Image(data=content, format=(file.media_type or "").split("/")[-1])]
    if content is None:
        return f"{header}\nThis file cannot be shown here. Use download_attachment to get it."
    if not content.strip():
        scan = file.media_type == "application/pdf"
        return f"{header}\n" + (
            "The PDF has no text layer; it is probably a scan (skan). No OCR is done here."
            if scan
            else "The file has no text."
        )
    return f"{header}\n{render.cut(content, max_chars)}"
