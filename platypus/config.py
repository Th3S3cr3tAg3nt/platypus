"""Configuration loading for the Platypus management plane.

Core phases keep ``PyYAML`` as the only runtime dependency.  Configuration is
loaded from embedded defaults, ``config/defaults.yaml`` in the install root,
then an optional ``config/config.yaml`` override.  This keeps the Pi install
self-contained while still allowing operators to change names, PINs and the
Bluetooth network without editing Python.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Union

import yaml

from .gadget.manager import DEFAULT_INSTALL_ROOT
from .paths import runtime_paths

EMBEDDED_DEFAULTS: Dict[str, Any] = {
    "device": {
        "name_prefix": "Platypus",
    },
    "bluetooth": {
        "enabled": True,
        "adapter": "hci0",
        "discoverable": True,
        "pairable": True,
        "name": "",
        "bridge": "br0",
        "address": "10.42.0.1/24",
        "dhcp_start": "10.42.0.2",
        "dhcp_end": "10.42.0.50",
        "dhcp_netmask": "255.255.255.0",
        "dhcp_lease": "24h",
        "dns_enabled": False,
        "web_port": 8080,
    },
    # Web defaults live in WebConfig so legacy ``bluetooth.pin`` and
    # ``bluetooth.web_port`` overrides still take effect when no explicit
    # ``web`` section is supplied.
}


def deep_merge(base: Dict[str, Any], override: Mapping[str, Any]) -> Dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""

    result = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _read_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def host_from_address(address: str) -> str:
    """Return the host part of a CIDR address such as ``10.42.0.1/24``."""

    return address.split("/", 1)[0].strip()


@dataclass
class BluetoothConfig:
    """Settings used by :mod:`platypus.bluetooth`."""

    enabled: bool = True
    adapter: str = "hci0"
    discoverable: bool = True
    pairable: bool = True
    name: str = ""
    name_prefix: str = "Platypus"
    bridge: str = "br0"
    address: str = "10.42.0.1/24"
    dhcp_start: str = "10.42.0.2"
    dhcp_end: str = "10.42.0.50"
    dhcp_netmask: str = "255.255.255.0"
    dhcp_lease: str = "24h"
    dns_enabled: bool = False
    web_port: int = 8080
    state_dir: Path = field(
        init=False, default_factory=lambda: Path("/opt/platypus/state/bluetooth")
    )

    @property
    def host(self) -> str:
        return host_from_address(self.address)


@dataclass
class WebConfig:
    """Settings used by the management web server."""

    enabled: bool = True
    host: str = "auto"
    port: int = 8080
    auth_enabled: bool = True
    user: str = "platypus"
    pin: str = "123456"


@dataclass
class Config:
    """Merged Platypus configuration."""

    root: Path = Path(DEFAULT_INSTALL_ROOT)
    raw: Dict[str, Any] = field(default_factory=lambda: dict(EMBEDDED_DEFAULTS))
    bluetooth: BluetoothConfig = field(default_factory=BluetoothConfig)
    web: WebConfig = field(default_factory=WebConfig)

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.bluetooth.state_dir = runtime_paths(self.root).bluetooth_dir
        if self.web.port in (None, 0):
            self.web.port = self.bluetooth.web_port

    def web_host(self) -> str:
        """Resolve the configured web bind host."""

        if not self.web.host or self.web.host in {"auto", "bluetooth", "bt"}:
            return self.bluetooth.host
        return self.web.host

    def web_url(self) -> str:
        host = self.web_host()
        display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
        return f"http://{display_host}:{self.web.port}/"


def load_config(
    root: Union[str, Path] = DEFAULT_INSTALL_ROOT,
    *,
    override_path: Optional[Union[str, Path]] = None,
    overrides: Optional[Mapping[str, Any]] = None,
) -> Config:
    """Load and merge Platypus configuration files."""

    install_root = Path(root)
    merged = deep_merge(EMBEDDED_DEFAULTS, _read_yaml(install_root / "config" / "defaults.yaml"))
    merged = deep_merge(merged, _read_yaml(install_root / "config" / "config.yaml"))
    if override_path is not None:
        merged = deep_merge(merged, _read_yaml(Path(override_path)))
    if overrides:
        merged = deep_merge(merged, overrides)

    device = merged.get("device") or {}
    bluetooth = merged.get("bluetooth") or {}
    web = merged.get("web") or {}

    return Config(
        root=install_root,
        raw=merged,
        bluetooth=BluetoothConfig(
            enabled=bool(bluetooth.get("enabled", True)),
            adapter=str(bluetooth.get("adapter", "hci0")),
            discoverable=bool(bluetooth.get("discoverable", True)),
            pairable=bool(bluetooth.get("pairable", True)),
            name=str(bluetooth.get("name", "") or ""),
            name_prefix=str(device.get("name_prefix", "Platypus")),
            bridge=str(bluetooth.get("bridge", "br0")),
            address=str(bluetooth.get("address", "10.42.0.1/24")),
            dhcp_start=str(bluetooth.get("dhcp_start", "10.42.0.2")),
            dhcp_end=str(bluetooth.get("dhcp_end", "10.42.0.50")),
            dhcp_netmask=str(bluetooth.get("dhcp_netmask", "255.255.255.0")),
            dhcp_lease=str(bluetooth.get("dhcp_lease", "24h")),
            dns_enabled=bool(bluetooth.get("dns_enabled", False)),
            web_port=int(bluetooth.get("web_port", 8080)),
        ),
        web=WebConfig(
            enabled=bool(web.get("enabled", True)),
            host=str(web.get("host", "auto") or "auto"),
            port=int(web.get("port", bluetooth.get("web_port", 8080))),
            auth_enabled=bool(web.get("auth_enabled", True)),
            user=str(web.get("user", "platypus")),
            pin=str(web.get("pin", bluetooth.get("pin", "123456"))),
        ),
    )
