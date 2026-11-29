"""Append-only activity log shared by the CLI and management UI.

Events are written to ``state/platypus.log`` (or ``PLATYPUS_LOG_FILE``). This is
an operator-facing audit trail, not a Python logging handler: it is deliberately
small, human-readable, and safe on read-only roots (write failures are ignored).
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Union

from .paths import runtime_paths

_SECRET_KEYS = frozenset({"psk", "pin", "password", "passphrase", "secret", "auth"})
_MAX_VALUE = 200


def log_path(root: Union[str, Path]) -> Path:
    """Return the configured activity-log path."""

    return runtime_paths(root).log_file


def _clean(key: str, value: Any) -> str:
    if key.lower() in _SECRET_KEYS:
        return "<redacted>"
    text = " ".join(str(value).split())
    if len(text) > _MAX_VALUE:
        text = text[: _MAX_VALUE - 3] + "..."
    return text or "-"


def record(root: Union[str, Path], event: str, **fields: Any) -> None:
    """Append one event line; silently skip if the path is not writable."""

    path = log_path(root)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = [stamp, "platypus", " ".join(str(event).split()).upper()]
    parts += [f"{key}={_clean(key, value)}" for key, value in sorted(fields.items())]
    line = " ".join(parts) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        # A read-only or full filesystem must never break a CLI command or UI request.
        pass


def tail(root: Union[str, Path], limit: int = 200) -> List[str]:
    """Return the last ``limit`` log lines, or an empty list if unavailable."""

    path = log_path(root)
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    except OSError:
        return []
