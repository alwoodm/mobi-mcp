"""The file library."""

from ..errors import MobiError
from ..models import Attachment
from ..parsers.files import parse_file_library
from .core import TTL, Cached, ServiceCore


class FilesMixin(ServiceCore):
    def files(
        self, refresh: bool = False
    ) -> tuple[Cached[tuple[str, Attachment]], dict[str, Attachment]]:
        """The current library (baza plików) as `att:` ID and file, in page order, plus the
        message and homework attachments opened so far."""

        def library_id(file: Attachment) -> str:
            tail = file.source_ref.source_key.rsplit("=", 1)[-1] if file.source_ref else ""
            if not tail.isdigit():
                raise MobiError("The file library has a row without a numeric file ID.")
            return f"att:library:{tail}:0"

        def fetch() -> list[Attachment]:
            files = parse_file_library(self._session.get("/dziennik/bazaplikow", {}))
            for file in files:
                # The row's own ID is the stable key, so each file gets its own owner.
                self.register_attachments("library", library_id(file).split(":")[2], [file])
            return files

        files, fetched_at, stale = self._cached(
            "files", "", TTL["files"], fetch, Attachment, library_id, refresh=refresh
        )
        others = {
            id: Attachment.model_validate_json(payload)
            for id, payload in self._store.records("attachments").items()
            if not id.startswith("att:library:")
        }
        return ([(library_id(f), f) for f in files], fetched_at, stale), others
