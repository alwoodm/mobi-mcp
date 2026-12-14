from bs4 import BeautifulSoup

from ..errors import LayoutError
from ..models import Attachment, SourceRef
from .grades import logged_in, text

_LAYOUT = "The file library page has an unknown layout; the parser needs an update."
DOWNLOAD_PATH = "/dziennik/bazaplikow/"


def parse_file_library(html: str) -> list[Attachment]:
    """The files (baza plików) of the library; the page shows only a name and who added it."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    table = soup.select_one("#content table.spis")
    if table is None or text(table.select_one("tr.naglowek th")) != "Plik":
        raise LayoutError(_LAYOUT)
    found: list[Attachment] = []
    for row in table.select("tr.podswietl[rel]"):
        file_id = str(row["rel"]).strip()
        name = text(row.select_one("td"))
        if not file_id.isdigit() or not name:
            raise LayoutError(_LAYOUT)
        found.append(
            Attachment(
                source_ref=SourceRef(
                    origin="mobidziennik",
                    namespace="library_file",
                    scope_key="library",
                    # Relative on purpose: the service only requests it from the locked origin.
                    source_key=f"{DOWNLOAD_PATH}?pobierz={file_id}",
                ),
                filename=name,
            )
        )
    return found
