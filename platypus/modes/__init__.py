"""Mode definitions and active-mode selection for Platypus."""

from .errors import InvalidMode, ModeError, ModeNotFound
from .loader import (
    ACTIVE_FILENAME,
    MODE_SUFFIXES,
    Mode,
    list_modes,
    load_mode,
    load_mode_by_name,
    read_active_mode,
    resolve_mode_path,
    write_active_mode,
)

__all__ = [
    "ACTIVE_FILENAME",
    "MODE_SUFFIXES",
    "InvalidMode",
    "Mode",
    "ModeError",
    "ModeNotFound",
    "list_modes",
    "load_mode",
    "load_mode_by_name",
    "read_active_mode",
    "resolve_mode_path",
    "write_active_mode",
]
