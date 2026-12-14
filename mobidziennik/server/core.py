from collections.abc import Callable
from functools import cache, wraps
from pathlib import Path
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ..config import Settings
from ..errors import LayoutError, MobiError
from ..service import Service, open_service

mcp = MCPServer(
    "mobi-mcp",
    instructions=(
        "Read-only access to one student's mobiDziennik school register. Some results end "
        'with a "Page in mobiDziennik" line: give that link to the user when they ask where '
        "to see something. Grades carry the numeric value and weight the register uses; "
        "use them, and the weighted averages in list_grades, instead of guessing."
    ),
)
# Set by http_app: the download link line for a saved file. None over stdio.
link_for: Callable[[Path], str] | None = None
READ_ONLY = ToolAnnotations(read_only_hint=True)

Subject = Annotated[
    str | None, Field(description="Exact subject name (przedmiot), any letter case.")
]
Term = Annotated[
    int | None, Field(ge=1, description="Term number (okres), e.g. 1 or 2. Default: current.")
]
From = Annotated[str | None, Field(description="First day, ISO date, inclusive.")]
To = Annotated[str | None, Field(description="Last day, ISO date, inclusive.")]
Limit = Annotated[int, Field(description="Rows to return, 1 to 100.")]
Refresh = Annotated[bool, Field(description="Fetch from the school even if the store is fresh.")]


@cache
def service() -> Service:
    return open_service(Settings.from_env())


def page(path: str) -> str:
    """The line that tells where a result can be seen in mobiDziennik."""
    return f"Page in mobiDziennik (sign-in needed): {service().page_url(path)}"


def school_errors[**P, R](call: Callable[P, R]) -> Callable[P, R]:
    """Turn source errors into tool errors the model can read."""

    @wraps(call)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            try:
                return call(*args, **kwargs)
            except LayoutError:
                # The school sometimes answers with another page, mostly after a long pause.
                # Sections already read come from the store, so only the failed page is asked again.
                return call(*args, **kwargs)
        except LayoutError as error:
            saved = service().save_unrecognized(call.__name__)
            where = f" The page was saved to {saved} for diagnosis." if saved else ""
            raise ToolError(f"{error}{where}") from None
        except MobiError as error:
            raise ToolError(str(error)) from None

    return wrapper
