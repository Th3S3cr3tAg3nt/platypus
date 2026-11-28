"""USB gadget engine for Platypus."""

from .configfs import ConfigFS, MemoryFS, Operation
from .errors import (
    BindFailed,
    ConfigFSUnavailable,
    GadgetError,
    InvalidFunction,
    InvalidSpec,
    MassStorageBackingMissing,
    NoUDCFound,
)
from .functions import BOOT_KEYBOARD_REPORT_DESCRIPTOR, FunctionRequest, normalize_name
from .manager import GadgetManager, GadgetSpec, GadgetStatus
from .profiles import BUILTIN_PROFILES, get_builtin_profile, load_profile

__all__ = [
    "BOOT_KEYBOARD_REPORT_DESCRIPTOR",
    "BUILTIN_PROFILES",
    "BindFailed",
    "ConfigFS",
    "ConfigFSUnavailable",
    "FunctionRequest",
    "GadgetError",
    "GadgetManager",
    "GadgetSpec",
    "GadgetStatus",
    "InvalidFunction",
    "InvalidSpec",
    "MassStorageBackingMissing",
    "MemoryFS",
    "NoUDCFound",
    "Operation",
    "get_builtin_profile",
    "load_profile",
    "normalize_name",
]
