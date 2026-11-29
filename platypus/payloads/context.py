"""Runtime context and helper library available to payloads.

Payloads receive a :class:`PayloadContext` in-process and a matching set of
``PLATYPUS_*`` environment variables when they are launched as Python or Bash
scripts.  Loot, LED state and mode-switch helpers live here so payload authors
do not need to know the on-disk layout.
"""

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from ..gadget.manager import DEFAULT_INSTALL_ROOT, GadgetStatus
from ..modes import write_active_mode
from ..paths import runtime_paths
from .errors import PayloadError

PathLike = Union[str, Path]


def safe_name(value: str) -> str:
    """Turn a mode name into a safe single path component."""

    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value)).strip("_-")
    return cleaned or "manual"


def parse_ip_addr_output(text: str) -> Dict[str, Dict[str, Any]]:
    """Parse ``ip -o addr show`` output into a small interface map."""

    interfaces: Dict[str, Dict[str, Any]] = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        name = fields[1].rstrip(":")
        family = fields[2]
        address = fields[3].split("/", 1)[0]
        entry = interfaces.setdefault(name, {"ipv4": [], "ipv6": []})
        key = "ipv4" if family == "inet" else "ipv6" if family == "inet6" else None
        if key:
            entry[key].append(address)
    for name in interfaces:
        address_file = Path("/sys/class/net") / name / "address"
        try:
            interfaces[name]["mac"] = address_file.read_text(encoding="utf-8").strip()
        except OSError:
            interfaces[name]["mac"] = ""
    return interfaces


def network_info() -> Dict[str, Dict[str, Any]]:
    """Return IPv4/IPv6 addresses for all interfaces via ``ip -o addr show``."""

    try:
        result = subprocess.run(
            ["ip", "-o", "addr", "show"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0:
        return {}
    return parse_ip_addr_output(result.stdout)


@dataclass
class PayloadContext:
    """State handed to payload runners and exposeable to scripts."""

    install_root: Path = Path(DEFAULT_INSTALL_ROOT)
    mode_name: str = "manual"
    gadget: Optional[GadgetStatus] = None
    loot_dir: Optional[Path] = None
    sleep_fn: Callable[[float], None] = time.sleep
    network_fn: Callable[[], Dict[str, Dict[str, Any]]] = field(default=network_info)

    def __post_init__(self) -> None:
        self.install_root = Path(self.install_root)
        if self.loot_dir is None:
            self.loot_dir = runtime_paths(self.install_root).loot_dir / safe_name(self.mode_name)
        else:
            self.loot_dir = Path(self.loot_dir)

    # -- environment -------------------------------------------------
    def environment(self) -> Dict[str, str]:
        env = dict(os.environ)
        functions = self.gadget.functions if self.gadget is not None else []
        env.update(
            {
                "PLATYPUS_ROOT": str(self.install_root),
                "PLATYPUS_MODE": self.mode_name,
                "PLATYPUS_LOOT_DIR": str(self.loot_dir),
                "PLATYPUS_UDC": self.gadget.udc if self.gadget is not None else "",
                "PLATYPUS_USB_FUNCTIONS": ",".join(functions),
                "PYTHONPATH": os.pathsep.join(
                    filter(None, [str(self.install_root), env.get("PYTHONPATH", "")])
                ),
            }
        )
        return env

    # -- loot --------------------------------------------------------
    def write_loot(self, name: str, data: Union[str, bytes]) -> Path:
        """Write a loot file under ``state/loot/<mode>/`` and return its path."""

        filename = Path(str(name)).name
        if not filename:
            raise PayloadError("loot name must not be empty")
        if not Path(filename).suffix:
            filename += ".txt"
        assert self.loot_dir is not None
        target = self.loot_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            target.write_bytes(data)
        else:
            target.write_text(str(data), encoding="utf-8")
        return target

    def list_loot(self) -> List[Path]:
        assert self.loot_dir is not None
        if not self.loot_dir.is_dir():
            return []
        return sorted(path for path in self.loot_dir.rglob("*") if path.is_file())

    # -- helpers -----------------------------------------------------
    def set_led(self, state: str) -> Path:
        """Record a declarative LED state under ``state/led``."""

        target = runtime_paths(self.install_root).led_file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{state}\n", encoding="utf-8")
        return target

    def switch_mode(self, name: str) -> Path:
        """Select a different boot mode for the next boot."""

        return write_active_mode(self.install_root / "modes", name)

    def interfaces(self) -> Dict[str, Dict[str, Any]]:
        return self.network_fn()

    def wait_for_ip(
        self,
        interface: Optional[str] = None,
        timeout: float = 30.0,
        interval: float = 1.0,
    ) -> bool:
        """Wait until ``interface`` (or any non-loopback interface) has an IPv4."""

        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            information = self.interfaces()
            names = [interface] if interface else [
                name for name in information if name != "lo"
            ]
            for name in names:
                if information.get(name, {}).get("ipv4"):
                    return True
            if time.monotonic() >= deadline:
                return False
            self.sleep_fn(max(0.0, float(interval)))
