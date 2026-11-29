"""Errors raised by the Phase 3 payload runtime."""


class PayloadError(Exception):
    """Base class for payload-related errors."""


class PayloadNotFound(PayloadError):
    """A payload file could not be found."""


class UnsupportedPayload(PayloadError):
    """A payload type has no registered runner."""


class PayloadFailed(PayloadError):
    """A payload started but did not complete successfully."""


class DuckySyntaxError(PayloadError):
    """A DuckyScript line could not be parsed."""


class HIDUnavailable(PayloadError):
    """A DuckyScript needed /dev/hidg0 but no HID gadget was available."""
