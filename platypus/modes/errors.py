"""Errors raised by the mode system."""


class ModeError(Exception):
    """Base class for mode-related errors."""


class ModeNotFound(ModeError):
    """A named mode could not be found on disk."""


class InvalidMode(ModeError):
    """A mode file is missing required fields or is malformed."""
