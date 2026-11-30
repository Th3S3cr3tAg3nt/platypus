"""One payload staged to run automatically after the next boot.

The staged reference is stored root-relative (for example
``payloads/ducky/rickroll.txt``) so the orchestrator can append it to the
active mode's payload list without knowing which directory the caller used.
"""

from pathlib import Path
from typing import Optional, Union

from .paths import runtime_paths

STAGED_PAYLOAD_FILENAME = "staged_payload"


def staged_payload_file(root: Union[str, Path]) -> Path:
    return runtime_paths(root).state_dir / STAGED_PAYLOAD_FILENAME


def read_staged_payload(root: Union[str, Path]) -> Optional[str]:
    """Return the root-relative staged payload path, or ``None``."""

    try:
        value = staged_payload_file(root).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def write_staged_payload(root: Union[str, Path], payload_path: str) -> Path:
    """Stage a root-relative payload path."""

    path = staged_payload_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload_path.strip() + "\n", encoding="utf-8")
    return path


def clear_staged_payload(root: Union[str, Path]) -> bool:
    """Remove the staged payload; return whether one existed."""

    try:
        staged_payload_file(root).unlink()
    except FileNotFoundError:
        return False
    return True


def payload_display_path(staged_path: str) -> str:
    """Shorten a staged root-relative path to its payload-relative form."""

    prefix = "payloads/"
    return staged_path[len(prefix):] if staged_path.startswith(prefix) else staged_path
