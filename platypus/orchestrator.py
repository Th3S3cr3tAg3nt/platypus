"""Mode orchestrator – applies the staged mode and runs its full boot flow.

The orchestrator applies the staged (next-boot) mode's USB gadget, executes its
payloads through the Phase 3 runtime, records the current mode, and then
applies ``on_finish`` transitions.
"""

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from .gadget import ConfigFS, GadgetManager, GadgetStatus
from .gadget.manager import DEFAULT_GADGET_NAME
from .modes import (
    Mode,
    ModeError,
    ModeNotFound,
    load_mode_by_name,
    read_staged_mode,
    staged_mode_or_default,
    write_staged_mode,
)
from .paths import runtime_paths
from .requirements import (
    CapabilityProbe,
    RequirementError,
    describe_missing,
    payload_requirements,
    requires_timeout,
    wait_for_capabilities,
)
from .payloads import PayloadContext, PayloadResult, PayloadRunner
from .staging import clear_staged_payload, read_staged_payload

CURRENT_MODE_FILENAME = "current_mode"
BOOT_STAGE_ALL = "all"
BOOT_STAGE_GADGET = "gadget"
BOOT_STAGE_PAYLOADS = "payloads"
BOOT_STAGES = (BOOT_STAGE_ALL, BOOT_STAGE_GADGET, BOOT_STAGE_PAYLOADS)
LEGACY_APPLIED_MODE_FILENAME = "applied_mode"


def read_current_mode(root: Union[str, Path]) -> Optional[str]:
    """Return the mode whose gadget is attached right now, or None.

    ``state/current_mode`` is canonical.  ``state/applied_mode`` is read as a
    legacy fallback for older installs.
    """

    state_dir = runtime_paths(root).state_dir
    for filename in (CURRENT_MODE_FILENAME, LEGACY_APPLIED_MODE_FILENAME):
        try:
            value = (state_dir / filename).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return None


# Backwards-compatible alias for callers written before the current/staged
# terminology was introduced.
read_applied_mode = read_current_mode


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
        probe: Optional[CapabilityProbe] = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.root = Path(install_root)
        self.modes_dir = self.root / "modes"
        self.staged_file = self.modes_dir / "staged"
        self.fs = fs
        self.udc = udc
        self.runner = runner
        self.run_payloads = run_payloads
        self.probe = probe or CapabilityProbe(gadget_status=self._gadget_status)
        self._sleep = sleep
        self._clock = clock

    @property
    def current_mode_file(self) -> Path:
        return runtime_paths(self.root).state_dir / CURRENT_MODE_FILENAME

    def _record_current_mode(self, name: str) -> None:
        """Remember which mode is actually on the USB port right now."""

        try:
            path = self.current_mode_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name + "\n", encoding="utf-8")
            # Remove the legacy pointer so the two files cannot disagree.
            try:
                (path.parent / LEGACY_APPLIED_MODE_FILENAME).unlink()
            except FileNotFoundError:
                pass
        except OSError:
            pass

    def get_staged_mode_name(self) -> Optional[str]:
        return read_staged_mode(self.modes_dir)

    def set_staged_mode(self, name: str) -> Path:
        """Validate that a mode exists, then point ``modes/staged`` at it."""

        # Resolve first so a typo cannot leave the device in a broken state.
        load_mode_by_name(name, self.modes_dir, install_root=self.root)
        return write_staged_mode(self.modes_dir, name)

    def load_mode(self, name: str) -> Mode:
        return load_mode_by_name(name, self.modes_dir, install_root=self.root)

    def _apply_gadget(self, mode: Mode) -> GadgetStatus:
        """Apply a mode's USB gadget, or detach USB for an empty mode.

        A mode with no functions is the deliberate "stealth" default: the
        configfs gadget is torn down and no USB device is presented.
        """

        manager = GadgetManager(fs=self.fs, udc=self.udc, install_root=self.root)
        if not mode.usb.functions:
            manager.teardown(DEFAULT_GADGET_NAME)
            return manager.status(DEFAULT_GADGET_NAME)
        return manager.apply(mode.usb)

    # Backwards-compatible aliases retained for older call sites.
    get_active_mode_name = get_staged_mode_name
    set_active_mode = set_staged_mode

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
        """Apply a mode's gadget without running payloads or on_finish actions.

        This records the **current** mode but never changes the **staged**
        (next-boot) selection.
        """

        mode = self.load_mode(name)
        status = self._apply_gadget(mode)
        self._record_current_mode(mode.name)
        return BootResult(mode=mode.name, gadget=status, payloads=mode.payload)

    def _gadget_status(self) -> GadgetStatus:
        return GadgetManager(fs=self.fs, udc=self.udc, install_root=self.root).status()

    def _apply_staged_mode(self) -> Tuple[Mode, GadgetStatus]:
        """Apply the staged mode's gadget and record it as the current mode."""

        name = self.get_staged_mode_name()
        if not name:
            # Fresh or hand-edited installs fall back to the stealth mode,
            # which presents no USB device at all.
            name = staged_mode_or_default(self.modes_dir)
        if not name:
            raise ModeNotFound(
                f"no staged mode set ({self.staged_file} is missing or empty)"
            )

        mode = self.load_mode(name)
        status = self._apply_gadget(mode)
        self._record_current_mode(mode.name)
        return mode, status

    def _current_mode_for_payloads(self) -> Mode:
        """The mode whose gadget is attached, so payloads match the USB device."""

        name = read_current_mode(self.root) or staged_mode_or_default(self.modes_dir)
        if not name:
            raise ModeNotFound(
                f"no current or staged mode ({self.staged_file} is missing or empty)"
            )
        return self.load_mode(name)

    def run(self, stage: str = BOOT_STAGE_ALL) -> BootResult:
        """Run the boot flow, or one half of it.

        ``gadget`` applies the staged mode's USB gadget only, so the USB device
        and the management plane come up without waiting for payloads.
        ``payloads`` runs the current mode's payloads (plus the staged payload)
        and then applies ``on_finish``.  ``all`` does both in order.
        """

        if stage not in BOOT_STAGES:
            raise ValueError(f"unknown boot stage {stage!r}")

        if stage == BOOT_STAGE_PAYLOADS:
            mode = self._current_mode_for_payloads()
            status = self._gadget_status()
        else:
            mode, status = self._apply_staged_mode()
            if stage == BOOT_STAGE_GADGET:
                return BootResult(mode=mode.name, gadget=status, payloads=mode.payload)

        mode_payloads, staged_index = self._payloads_for_boot(mode)
        results: List[PayloadResult] = []
        if self.run_payloads and mode_payloads:
            results = self._run_payloads(mode, status, mode_payloads, staged_index)

        return BootResult(
            mode=mode.name,
            gadget=status,
            payloads=mode_payloads,
            results=results,
            actions=self._finish(mode),
        )

    def _run_payloads(
        self,
        mode: Mode,
        status: GadgetStatus,
        payloads: List[Dict[str, Any]],
        staged_index: Optional[int],
    ) -> List[PayloadResult]:
        runner = self.runner or PayloadRunner(
            PayloadContext(self.root, mode_name=mode.name, gadget=status)
        )
        results = [self._run_one_payload(runner, entry) for entry in payloads]
        # A staged payload is one-shot: clear it after a successful boot run,
        # but keep it if it failed (or was blocked) so the operator can inspect it.
        if staged_index is not None and staged_index < len(results):
            if results[staged_index].ok:
                clear_staged_payload(self.root)
        return results

    def _run_one_payload(self, runner: PayloadRunner, entry: Dict[str, Any]) -> PayloadResult:
        payload_type = str(entry.get("type", "unknown"))
        filename = str(entry.get("file", "<unknown>"))
        try:
            names = payload_requirements(entry, self.root)
            timeout = requires_timeout(entry)
        except RequirementError as exc:
            return PayloadResult(payload_type, filename, False, error=str(exc))

        if names:
            missing = wait_for_capabilities(
                names, self.probe, timeout, sleep=self._sleep, clock=self._clock
            )
            if missing:
                error = describe_missing(missing, timeout)
                return PayloadResult(payload_type, filename, False, error=error)
        return runner.run_one(entry)

    def _finish(self, mode: Mode) -> List[str]:
        """Apply ``on_finish``.  Only ``switch_to`` changes persistent state."""

        actions: List[str] = []
        on_finish = mode.on_finish.strip()
        if on_finish.lower() in {"none", ""}:
            pass
        elif on_finish.lower().startswith("switch_to "):
            target = on_finish.split(None, 1)[1].strip()
            try:
                # Validate the target before changing the persistent pointer.
                self.set_staged_mode(target)
            except ModeError as exc:
                actions.append(f"invalid switch_to target {target!r}: {exc}")
            else:
                actions.append(f"switched staged mode to {target}")
        elif on_finish.lower() in {"reboot", "poweroff"}:
            # Deliberately not executed automatically.
            actions.append(f"{on_finish} requested (not executed automatically)")
        else:
            actions.append(f"unknown on_finish action: {on_finish!r}")
        return actions
