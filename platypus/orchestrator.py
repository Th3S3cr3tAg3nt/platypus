"""Mode orchestrator – selects the active mode and builds its USB gadget.

Phase 2 wires up mode loading, active-mode selection, gadget application and
``on_finish`` transitions.  Payload execution is intentionally deferred to
Phase 3; the parsed payload list is carried through so that layer has a clean
entry point.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .gadget import ConfigFS, GadgetManager, GadgetStatus
from .modes import (
    Mode,
    ModeError,
    ModeNotFound,
    load_mode_by_name,
    read_active_mode,
    write_active_mode,
)


@dataclass
class BootResult:
    """Outcome of an orchestrator run."""

    mode: str
    gadget: Optional[GadgetStatus] = None
    payloads: List[Dict[str, Any]] = field(default_factory=list)
    actions: List[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"[orchestrator] Mode: {self.mode}"]
        if self.gadget is not None:
            lines.append(self.gadget.render())
        else:
            lines.append("  Gadget: (not applied)")
        if self.payloads:
            lines.append(f"  Payloads: {len(self.payloads)} queued (execution arrives in Phase 3)")
        else:
            lines.append("  Payloads: none")
        for action in self.actions:
            lines.append(f"  Action: {action}")
        return "\n".join(lines)


class Orchestrator:
    def __init__(
        self,
        install_root: Union[str, Path] = "/opt/platypus",
        *,
        fs: Optional[ConfigFS] = None,
        udc: Optional[str] = None,
    ) -> None:
        self.root = Path(install_root)
        self.modes_dir = self.root / "modes"
        self.active_file = self.modes_dir / "active"
        self.fs = fs
        self.udc = udc

    def get_active_mode_name(self) -> Optional[str]:
        return read_active_mode(self.modes_dir)

    def set_active_mode(self, name: str) -> Path:
        """Validate that a mode exists, then point ``modes/active`` at it."""

        # Resolve first so a typo cannot leave the device in a broken state.
        load_mode_by_name(name, self.modes_dir, install_root=self.root)
        return write_active_mode(self.modes_dir, name)

    def load_mode(self, name: str) -> Mode:
        return load_mode_by_name(name, self.modes_dir, install_root=self.root)

    def apply_mode(self, name: str) -> BootResult:
        """Apply a mode's gadget without running payloads or on_finish actions."""

        mode = self.load_mode(name)
        manager = GadgetManager(fs=self.fs, udc=self.udc, install_root=self.root)
        status = manager.apply(mode.usb)
        return BootResult(mode=mode.name, gadget=status, payloads=mode.payload)

    def run(self) -> BootResult:
        name = self.get_active_mode_name()
        if not name:
            raise ModeNotFound(f"no active mode set ({self.active_file} is missing or empty)")

        mode = self.load_mode(name)
        manager = GadgetManager(fs=self.fs, udc=self.udc, install_root=self.root)
        status = manager.apply(mode.usb)

        actions: List[str] = []
        on_finish = mode.on_finish.strip()
        if on_finish.lower() in {"none", ""}:
            pass
        elif on_finish.lower().startswith("switch_to "):
            target = on_finish.split(None, 1)[1].strip()
            try:
                # Validate the target before changing the persistent pointer.
                self.set_active_mode(target)
            except ModeError as exc:
                actions.append(f"invalid switch_to target {target!r}: {exc}")
            else:
                actions.append(f"switched active mode to {target}")
        elif on_finish.lower() in {"reboot", "poweroff"}:
            # Deliberately not executed automatically in Phase 2.
            actions.append(f"{on_finish} requested (not executed automatically)")
        else:
            actions.append(f"unknown on_finish action: {on_finish!r}")

        return BootResult(
            mode=mode.name,
            gadget=status,
            payloads=mode.payload,
            actions=actions,
        )
