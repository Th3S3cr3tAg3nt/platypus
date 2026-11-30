"""Capabilities a payload can declare and the checks that prove they are ready.

A payload declares what it needs either in its mode entry::

    payload:
      - file: payloads/ducky/rickroll.txt
        requires: [hid]
        requires_timeout: 30

or in a header line inside the payload file itself (so a staged payload that
has no mode entry still carries its requirements)::

    REM requires: hid           # DuckyScript
    # requires: network         # Python / Bash

Before a payload runs, the orchestrator waits up to ``requires_timeout``
seconds for every capability to become ready.  A payload whose requirements
are still missing is reported as failed and is not executed.
"""

import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from .gadget import GadgetManager, GadgetStatus

DEFAULT_REQUIRES_TIMEOUT = 30.0
HEADER_SCAN_LINES = 40

CAPABILITIES: Dict[str, str] = {
    "usb-gadget": "a USB gadget is bound to a USB device controller",
    "hid": "keyboard device /dev/hidg0 exists",
    "storage": "a mass-storage function is part of the USB gadget",
    "usb-net": "an ECM/RNDIS/EEM network interface from the gadget is up",
    "network": "some interface other than loopback has an IPv4 address",
    "bluetooth": "a Bluetooth controller (hci0) is present",
    "wifi": "a Wi-Fi interface (wlan0) is present",
}

_HEADER_RE = re.compile(r"^\s*(?:REM|#|//)\s*requires\s*:\s*(.+?)\s*$", re.IGNORECASE)
_USB_NET_FUNCTIONS = ("ecm", "rndis", "eem")


class RequirementError(ValueError):
    """A capability name is unknown or a requirement value is malformed."""


def normalize_requirements(values: Any) -> List[str]:
    """Return a de-duplicated list of known capability names.

    Accepts a list, or a single string with comma/space separated names.
    """

    if values is None:
        return []
    if isinstance(values, str):
        values = re.split(r"[,\s]+", values)
    if not isinstance(values, (list, tuple)):
        raise RequirementError("requires must be a list of capability names")

    names: List[str] = []
    for value in values:
        name = str(value).strip().lower()
        if not name:
            continue
        if name not in CAPABILITIES:
            known = ", ".join(sorted(CAPABILITIES))
            raise RequirementError(f"unknown capability {name!r} (known: {known})")
        if name not in names:
            names.append(name)
    return names


def header_requirements(path: Union[str, Path]) -> List[str]:
    """Read ``requires:`` header lines from the first lines of a payload file."""

    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    declared: List[str] = []
    for line in text.splitlines()[:HEADER_SCAN_LINES]:
        match = _HEADER_RE.match(line)
        if match:
            declared.extend(re.split(r"[,\s]+", match.group(1)))
    return normalize_requirements(declared)


def payload_requirements(entry: Mapping[str, Any], install_root: Union[str, Path]) -> List[str]:
    """Return every capability a payload entry needs, mode and header combined."""

    names = normalize_requirements(entry.get("requires"))
    filename = entry.get("file")
    if filename:
        path = Path(str(filename)).expanduser()
        if not path.is_absolute():
            path = Path(install_root) / path
        for name in header_requirements(path):
            if name not in names:
                names.append(name)
    return names


def requires_timeout(entry: Mapping[str, Any]) -> float:
    value = entry.get("requires_timeout", DEFAULT_REQUIRES_TIMEOUT)
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise RequirementError(f"requires_timeout must be a number, got {value!r}") from exc
    if timeout < 0:
        raise RequirementError("requires_timeout must not be negative")
    return timeout


@dataclass
class CapabilityState:
    name: str
    ready: bool
    detail: str


class CapabilityProbe:
    """Answers "is this capability ready right now?" for the running system.

    The probe takes its inputs as callables so tests can supply fake hardware
    and the orchestrator can reuse its configfs adapter.
    """

    def __init__(
        self,
        gadget_status: Callable[[], GadgetStatus],
        interfaces: Optional[Callable[[], Dict[str, Dict[str, Any]]]] = None,
        *,
        sys_root: Union[str, Path] = "/",
        hid_device: str = "/dev/hidg0",
    ) -> None:
        self._gadget_status = gadget_status
        if interfaces is None:
            # Imported lazily: payloads.context imports the modes package, which
            # imports this module for requirement parsing.
            from .payloads.context import network_info

            interfaces = network_info
        self._interfaces = interfaces
        self._sys_root = Path(sys_root)
        self._hid_device = hid_device

    def check(self, name: str) -> CapabilityState:
        try:
            ready, detail = getattr(self, f"_check_{name.replace('-', '_')}")()
        except Exception as exc:  # a broken probe must never crash the boot run
            ready, detail = False, f"probe failed: {type(exc).__name__}: {exc}"
        return CapabilityState(name, ready, detail)

    def check_all(self, names: Iterable[str]) -> List[CapabilityState]:
        return [self.check(name) for name in names]

    def _check_usb_gadget(self) -> Tuple[bool, str]:
        status = self._gadget_status()
        if status.active and status.udc:
            return True, f"bound to {status.udc}"
        return False, "no USB gadget bound to a UDC"

    def _check_hid(self) -> Tuple[bool, str]:
        path = Path(self._hid_device)
        if path.exists() and stat.S_ISCHR(path.stat().st_mode):
            return True, f"{path} present"
        return False, f"{path} missing (apply a mode with the hid function)"

    def _check_storage(self) -> Tuple[bool, str]:
        functions = self._gadget_status().functions
        if any(item.startswith("mass_storage") for item in functions):
            return True, "mass_storage attached"
        return False, "no mass_storage function in the current gadget"

    def _check_usb_net(self) -> Tuple[bool, str]:
        functions = self._gadget_status().functions
        interfaces = self._interfaces()
        for item in functions:
            kind, _, iface = item.partition(".")
            if kind in _USB_NET_FUNCTIONS and iface in interfaces:
                return True, f"{iface} up"
        return False, "no ECM/RNDIS/EEM interface from the current gadget"

    def _check_network(self) -> Tuple[bool, str]:
        for name, info in self._interfaces().items():
            if name != "lo" and info.get("ipv4"):
                return True, f"{name} has {info['ipv4'][0]}"
        return False, "no interface with an IPv4 address"

    def _check_bluetooth(self) -> Tuple[bool, str]:
        path = self._sys_root / "sys/class/bluetooth/hci0"
        if path.exists():
            return True, "hci0 present"
        return False, "no Bluetooth controller (hci0)"

    def _check_wifi(self) -> Tuple[bool, str]:
        path = self._sys_root / "sys/class/net/wlan0"
        if path.exists():
            return True, "wlan0 present"
        return False, "no Wi-Fi interface (wlan0)"


def default_probe(install_root: Union[str, Path]) -> CapabilityProbe:
    manager = GadgetManager(install_root=install_root)
    return CapabilityProbe(gadget_status=manager.status)


def wait_for_capabilities(
    names: Sequence[str],
    probe: CapabilityProbe,
    timeout: float,
    *,
    interval: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> List[CapabilityState]:
    """Poll until every capability is ready or the timeout passes.

    Returns the states that are still not ready (an empty list means success).
    """

    deadline = clock() + max(timeout, 0.0)
    while True:
        missing = [state for state in probe.check_all(names) if not state.ready]
        if not missing or clock() >= deadline:
            return missing
        sleep(min(interval, max(deadline - clock(), 0.0)))


def describe_missing(missing: Sequence[CapabilityState], timeout: float) -> str:
    names = ", ".join(state.name for state in missing)
    details = "; ".join(f"{state.name}: {state.detail}" for state in missing)
    return f"missing requirement(s) {names} after {timeout:g}s ({details})"
