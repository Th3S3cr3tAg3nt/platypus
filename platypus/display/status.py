"""The facts the e-Paper screen shows: current mode, staged mode and payload."""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from ..modes import read_staged_mode, staged_mode_or_default
from ..orchestrator import read_current_mode
from ..staging import payload_display_path, read_staged_payload


@dataclass(frozen=True)
class DisplayStatus:
    """A snapshot of what the device is set to do."""

    current_mode: Optional[str]
    staged_mode: Optional[str]
    staged_mode_is_default: bool
    staged_payload: Optional[str]

    @property
    def armed(self) -> bool:
        """A payload is queued to run on the next boot."""

        return self.staged_payload is not None


def gather_status(root: Union[str, Path]) -> DisplayStatus:
    root = Path(root)
    modes_dir = root / "modes"
    explicit = read_staged_mode(modes_dir)
    staged = explicit or staged_mode_or_default(modes_dir)
    reference = read_staged_payload(root)
    return DisplayStatus(
        current_mode=read_current_mode(root),
        staged_mode=staged,
        staged_mode_is_default=bool(staged) and not explicit,
        staged_payload=payload_display_path(reference) if reference else None,
    )
