"""File and attachment rows."""

from ..models import (
    Attachment,
)


def file_line(id: str, file: Attachment) -> str:
    """ID, name, size and where the file is attached (library, message, homework)."""
    where = id.split(":")[1] if id.count(":") >= 3 else "-"
    size = f"{file.size_bytes} B" if file.size_bytes is not None else "-"
    return " | ".join((id, file.filename, size, where))


def attachment_line(id: str, file: Attachment) -> str:
    """ID, name, size and media type of a downloaded attachment (never its link)."""
    size = f"{file.size_bytes} B" if file.size_bytes is not None else "-"
    return " | ".join((id, file.filename, size, file.media_type or "-"))
