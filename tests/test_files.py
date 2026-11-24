from pathlib import Path

import pytest

from mobidziennik.errors import MobiError
from mobidziennik.parsers.files import parse_file_library

HTML = (Path(__file__).parent / "fixtures" / "files" / "bazaplikow.html").read_text()


def test_library_rows_become_attachments_with_download_links() -> None:
    files = parse_file_library(HTML)
    assert len(files) == 5
    assert files[0].filename == "Osoba207__Tekst364__Tekst365_Tekst366_Tekst367_PL (2).Tekst213"
    assert files[0].source_ref and files[0].source_ref.source_key == (
        "/dziennik/bazaplikow/?pobierz=10239"
    )


def test_empty_library_is_an_empty_list() -> None:
    import re

    assert (
        parse_file_library(re.sub(r"<tr class=\"podswietl.*?</tr>", "", HTML, flags=re.DOTALL))
        == []
    )


def test_login_page_raises() -> None:
    with pytest.raises(MobiError, match="login page"):
        parse_file_library('<form><input type="password"></form>')


def test_unknown_layout_raises() -> None:
    with pytest.raises(MobiError, match="parser needs an update"):
        parse_file_library("<div id='content'><h1>x</h1></div>")
