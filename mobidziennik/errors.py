class MobiError(Exception):
    """A safe, user-facing source or parsing error."""


class UnknownId(MobiError):
    """An ID that no listed record has: the caller should list first."""
