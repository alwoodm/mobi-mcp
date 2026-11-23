from typing import Literal

from pydantic import AwareDatetime, Field

from .common import Count, Entity, NamedRef, SourceRef, Text


class Attachment(Entity):
    filename: Text
    media_type: str | None = None
    size_bytes: Count | None = None
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    download_status: Literal["not_requested", "downloaded", "failed", "unknown"] = "unknown"


class MessageRecipient(Entity):
    person: NamedRef
    read_at: AwareDatetime | None = None
    is_read: bool | None = None


class Message(Entity):
    subject: str
    sender: NamedRef | None = None
    sent_at: AwareDatetime | None = None
    body_text: str | None = None
    recipients: list[MessageRecipient] | None = None
    attachments: list[Attachment] | None = None
    thread: SourceRef | None = None


class MessageFolder(Entity):
    name: Text
    parent: SourceRef | None = None


class MailboxItem(Entity):
    account: SourceRef
    message: Message
    direction: Literal["incoming", "outgoing"]
    folder: NamedRef | None = None
    received_at: AwareDatetime | None = None
    is_read: bool | None = None
    is_starred: bool | None = None
    is_trashed: bool | None = None


class MessageSummary(Entity):
    """One row of a mailbox list; the body is never read for it."""

    subject: str
    # The sender of a received message, the recipients of a sent one.
    party: str | None = None
    # Exactly as the list shows it, without a year: "wt., 10 listopada, 13:44".
    date_raw: str | None = None
    is_read: bool | None = None
    attachment_count: Count = 0
