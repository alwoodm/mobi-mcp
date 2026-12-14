from bs4 import BeautifulSoup

from ..errors import LayoutError
from ..models.school import ContextInfo
from .grades import logged_in, text


def parse_account(html: str) -> ContextInfo:
    """Student name and school from the start page (/mobile/glowna)."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    name = text(soup.select_one("#nav-head-user-right-name"))
    if not name:
        raise LayoutError("The start page has an unknown layout; the parser needs an update.")
    return ContextInfo(
        student=name,
        school=text(soup.select_one("#nav-head-btm-school")) or None,
    )


def parse_grade_term(html: str) -> str:
    """The current term label (e.g. "I okres") from the head of /mobile/oceny."""
    soup = BeautifulSoup(html, "html.parser")
    logged_in(soup)
    label = text(soup.select_one(".page-head-right-switch > div > span:not([class])"))
    if not label:
        raise LayoutError("The grades page shows no term; the parser needs an update.")
    return label
