class MobiError(Exception):
    """A safe, user-facing source or parsing error."""


class UnknownId(MobiError):
    """An ID that no listed record has: the caller should list first."""


class LayoutError(MobiError):
    """A page that does not look as the parser expects; the same request may work a moment later."""
