"""Mode definitions and staged-mode selection for Platypus."""

from .errors import InvalidMode, ModeError, ModeNotFound
from .loader import (
    DEFAULT_MODE_NAME,
    LEGACY_ACTIVE_FILENAME,
    MODE_SUFFIXES,
    STAGED_FILENAME,
    Mode,
    list_modes,
    load_mode,
    load_mode_by_name,
    read_active_mode,
    read_staged_mode,
    resolve_mode_path,
    staged_mode_or_default,
    write_active_mode,
    write_staged_mode,
)

__all__ = [
    "DEFAULT_MODE_NAME",
    "LEGACY_ACTIVE_FILENAME",
    "MODE_SUFFIXES",
    "STAGED_FILENAME",
    "InvalidMode",
    "Mode",
    "ModeError",
    "ModeNotFound",
    "list_modes",
    "load_mode",
    "load_mode_by_name",
    "read_active_mode",
    "read_staged_mode",
    "resolve_mode_path",
    "staged_mode_or_default",
    "write_active_mode",
    "write_staged_mode",
]
