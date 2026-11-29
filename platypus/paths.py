"""Centralised runtime write paths.

Everything that changes at runtime (PID files, DHCP leases, logs, LED state,
loot) is resolved here.  The defaults stay under ``<install-root>/state``, but
each location can be redirected with an environment variable so a read-only
root install can point volatile state at ``/run`` or another tmpfs without
code changes.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Mapping, Optional, Union

ENV_STATE = "PLATYPUS_STATE_DIR"
ENV_LOOT = "PLATYPUS_LOOT_DIR"
ENV_LOG = "PLATYPUS_LOG_FILE"
ENV_BLUETOOTH = "PLATYPUS_BLUETOOTH_STATE_DIR"
ENV_WIFI = "PLATYPUS_WIFI_STATE_DIR"
ENV_LED = "PLATYPUS_LED_FILE"
ENV_ARMING = "PLATYPUS_ARMING_IMAGE"

ENV_VARIABLES = (
    ENV_STATE,
    ENV_LOOT,
    ENV_LOG,
    ENV_BLUETOOTH,
    ENV_WIFI,
    ENV_LED,
    ENV_ARMING,
)


def _env_path(env: Mapping[str, str], name: str, default: Path) -> Path:
    value = env.get(name, "").strip()
    return Path(value).expanduser() if value else default


@dataclass
class RuntimePaths:
    """Resolved locations for runtime state under a Platypus install root."""

    root: Path
    state_dir: Path
    loot_dir: Path
    log_file: Path
    bluetooth_dir: Path
    wifi_dir: Path
    led_file: Path
    arming_image: Path
    sources: Dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_root(
        cls,
        root: Union[str, Path],
        env: Optional[Mapping[str, str]] = None,
    ) -> "RuntimePaths":
        environment = os.environ if env is None else env
        root_path = Path(root)
        state = _env_path(environment, ENV_STATE, root_path / "state")
        loot = _env_path(environment, ENV_LOOT, state / "loot")
        log = _env_path(environment, ENV_LOG, state / "platypus.log")
        bluetooth = _env_path(environment, ENV_BLUETOOTH, state / "bluetooth")
        wifi = _env_path(environment, ENV_WIFI, state / "wifi")
        led = _env_path(environment, ENV_LED, state / "led")
        arming = _env_path(environment, ENV_ARMING, state / "arming.img")
        sources = {
            label: name
            for label, name in (
                ("state", ENV_STATE),
                ("loot", ENV_LOOT),
                ("log", ENV_LOG),
                ("bluetooth", ENV_BLUETOOTH),
                ("wifi", ENV_WIFI),
                ("led", ENV_LED),
                ("arming image", ENV_ARMING),
            )
            if environment.get(name, "").strip()
        }
        return cls(
            root=root_path,
            state_dir=state,
            loot_dir=loot,
            log_file=log,
            bluetooth_dir=bluetooth,
            wifi_dir=wifi,
            led_file=led,
            arming_image=arming,
            sources=sources,
        )

    def prepare(self) -> None:
        """Create directories needed by the runtime; safe to call repeatedly."""

        for path in (
            self.state_dir,
            self.loot_dir,
            self.bluetooth_dir,
            self.wifi_dir,
            self.led_file.parent,
            self.arming_image.parent,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def render(self) -> str:
        rows = (
            ("state", self.state_dir, "volatile by design"),
            ("loot", self.loot_dir, "volatile unless redirected"),
            ("bluetooth", self.bluetooth_dir, "volatile (PID/leases/config)"),
            ("wifi", self.wifi_dir, "volatile (hostapd/dnsmasq config)"),
            ("log", self.log_file, "volatile unless redirected"),
            ("led", self.led_file, "volatile"),
            ("arming image", self.arming_image, "keep persistent"),
        )
        lines = ["Runtime write paths:"]
        for label, path, note in rows:
            source = self.sources.get(label)
            suffix = f" [${source}]" if source else ""
            lines.append(f"  {label:13} {path}{suffix} ({note})")
        return "\n".join(lines)


def runtime_paths(
    root: Union[str, Path],
    env: Optional[Mapping[str, str]] = None,
) -> RuntimePaths:
    """Convenience wrapper around :meth:`RuntimePaths.from_root`."""

    return RuntimePaths.from_root(root, env)
