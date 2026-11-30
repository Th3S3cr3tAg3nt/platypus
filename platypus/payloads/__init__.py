"""Phase 3 payload runtime: DuckyScript, Python/Bash runners, and helpers."""

from .context import PayloadContext, network_info, parse_ip_addr_output, safe_name
from .ducky import (
    DuckyCommand,
    DuckyInterpreter,
    HidKeyboard,
    char_report,
    key_code,
    parse_script,
    validate_script,
)
from .errors import (
    DuckySyntaxError,
    HIDUnavailable,
    PayloadError,
    PayloadFailed,
    PayloadNotFound,
    UnsupportedPayload,
)
from .runners import (
    PAYLOAD_SUFFIXES,
    TYPE_ALIASES,
    PayloadResult,
    PayloadRunner,
    infer_payload_type,
    normalize_payload,
)

__all__ = [
    "DuckyCommand",
    "DuckyInterpreter",
    "DuckySyntaxError",
    "HIDUnavailable",
    "HidKeyboard",
    "PAYLOAD_SUFFIXES",
    "TYPE_ALIASES",
    "PayloadContext",
    "PayloadError",
    "PayloadFailed",
    "PayloadNotFound",
    "PayloadResult",
    "PayloadRunner",
    "UnsupportedPayload",
    "char_report",
    "infer_payload_type",
    "key_code",
    "network_info",
    "normalize_payload",
    "parse_ip_addr_output",
    "parse_script",
    "safe_name",
    "validate_script",
]
