"""Mode orchestrator – selects the active mode and runs its full boot flow.

The orchestrator applies the active mode's USB gadget, executes its payloads
through the Phase 3 runtime, and then applies ``on_finish`` transitions.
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
from .paths import runtime_paths
from .payloads import PayloadContext, PayloadResult, PayloadRunner
from .staging import clear_staged_payload, read_staged_payload


def read_applied_mode(root: Union[str, Path]) -> Optional[str]:
    """Return the mode whose gadget was last applied, or None if unknown."""

    try:
        value = (runtime_paths(root).state_dir / "applied_mode").read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        return None
    return value or None


@dataclass
class BootResult:
    """Outcome of an orchestrator run."""

    mode: str
    gadget: Optional[GadgetStatus] = None
    payloads: List[Dict[str, Any]] = field(default_factory=list)
    results: List[PayloadResult] = field(default_factory=list)
    actions: List[str] = field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        return any(not result.ok for result in self.results)

    def render(self) -> str:
        lines = [f"[orchestrator] Mode: {self.mode}"]
        if self.gadget is not None:
            lines.append(self.gadget.render())
        else:
            lines.append("  Gadget: (not applied)")
        if self.results:
            lines.append(f"  Payloads: {len(self.results)} executed")
            for result in self.results:
                lines.append(result.render())
        elif self.payloads:
            lines.append(f"  Payloads: {len(self.payloads)} defined (not run)")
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
        runner: Optional[PayloadRunner] = None,
        run_payloads: bool = True,
    ) -> None:
        self.root = Path(install_root)
        self.modes_dir = self.root / "modes"
        self.active_file = self.modes_dir / "active"
        self.fs = fs
        self.udc = udc
        self.runner = runner
        self.run_payloads = run_payloads

    @property
    def applied_mode_file(self) -> Path:
        return runtime_paths(self.root).state_dir / "applied_mode"

    def _record_applied_mode(self, name: str) -> None:
        """Remember which mode is actually on the USB port right now."""

        try:
            path = self.applied_mode_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name + "\n", encoding="utf-8")
        except OSError:
            pass

    def get_active_mode_name(self) -> Optional[str]:
        return read_active_mode(self.modes_dir)

    def set_active_mode(self, name: str) -> Path:
        """Validate that a mode exists, then point ``modes/active`` at it."""

        # Resolve first so a typo cannot leave the device in a broken state.
        load_mode_by_name(name, self.modes_dir, install_root=self.root)
        return write_active_mode(self.modes_dir, name)

    def load_mode(self, name: str) -> Mode:
        return load_mode_by_name(name, self.modes_dir, install_root=self.root)

    def _payloads_for_boot(self, mode: Mode) -> tuple[List[Dict[str, Any]], Optional[int]]:
        """Return the mode's payloads plus the optional staged payload.

        The second item is the index of the staged payload in the returned
        list, or ``None`` when nothing is staged.
        """

        payloads = [dict(item) for item in mode.payload]
        staged = read_staged_payload(self.root)
        if not staged:
            return payloads, None
        for index, item in enumerate(payloads):
            if str(item.get("file", "")) == staged:
                return payloads, index
        payloads.append({"file": staged})
        return payloads, len(payloads) - 1

    def apply_mode(self, name: str) -> BootResult:
        """Apply a mode's gadget without running payloads or on_finish actions."""

        mode = self.load_mode(name)
        manager = GadgetManager(fs=self.fs, udc=self.udc, install_root=self.root)
        status = manager.apply(mode.usb)
        self._record_applied_mode(mode.name)
        return BootResult(mode=mode.name, gadget=status, payloads=mode.payload)

    def run(self) -> BootResult:
        name = self.get_active_mode_name()
        if not name:
            raise ModeNotFound(f"no active mode set ({self.active_file} is missing or empty)")

        mode = self.load_mode(name)
        manager = GadgetManager(fs=self.fs, udc=self.udc, install_root=self.root)
        status = manager.apply(mode.usb)
        self._record_applied_mode(mode.name)

        mode_payloads, staged_index = self._payloads_for_boot(mode)
        results: List[PayloadResult] = []
        if self.run_payloads and mode_payloads:
            runner = self.runner or PayloadRunner(
                PayloadContext(self.root, mode_name=mode.name, gadget=status)
            )
            results = runner.run_all(mode_payloads)
            # A staged payload is one-shot: clear it after a successful boot
            # run, but keep it if it failed so the operator can inspect it.
            if staged_index is not None and staged_index < len(results):
                if results[staged_index].ok:
                    clear_staged_payload(self.root)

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
            payloads=mode_payloads,
            results=results,
            actions=actions,
        )
