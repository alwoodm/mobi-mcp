"""Message rows."""

from ..models import (
    Message,
    MessageSummary,
)
from .common import SUBJECT_WIDTH, cut


def message(id: str, msg: Message, max_chars: int) -> list[str]:
    """Header, plain body cut at `max_chars`, and one line per attachment ID."""
    body = cut(msg.body_text or "", max_chars)
    lines = [f"{id} | {msg.subject}", f"From: {msg.sender.name if msg.sender else '-'}"]
    if msg.recipients is not None:
        lines.append("To: " + ", ".join(r.person.name for r in msg.recipients))
    lines += ["", body]
    for file in msg.attachments or []:
        size = f"{file.size_bytes} bytes" if file.size_bytes is not None else "size unknown"
        key = file.source_ref.source_key if file.source_ref else "-"
        lines.append(f"Attachment {key} | {file.filename} | {size}")
    return lines


def message_line(message: MessageSummary) -> str:
    key = message.source_ref.source_key if message.source_ref else "-"
    subject = message.subject
    if len(subject) > SUBJECT_WIDTH:
        subject = subject[: SUBJECT_WIDTH - 1] + "…"
    state = {None: "-", True: "read", False: "unread"}[message.is_read]
    files = f"{message.attachment_count} files" if message.attachment_count else "-"
    fields = (key, message.date_raw or "-", message.party or "-", subject, state, files)
    return " | ".join(fields)
