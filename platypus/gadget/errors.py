"""Typed exceptions for the Platypus USB gadget engine."""


class GadgetError(Exception):
    """Base class for all gadget-related errors."""


class ConfigFSError(GadgetError, OSError):
    """A configfs operation failed."""


class ConfigFSUnavailable(GadgetError):
    """The configfs usb_gadget hierarchy is not available."""


class NoUDCFound(GadgetError):
    """No USB device controller is available to bind."""


class BindFailed(GadgetError):
    """The gadget could not be bound to a UDC."""


class InvalidFunction(GadgetError):
    """A requested USB function is unknown or invalid."""


class InvalidSpec(GadgetError):
    """A gadget specification is internally inconsistent."""


class MassStorageBackingMissing(GadgetError):
    """A mass-storage function has no usable backing file."""
