"""Configuration loading for the Platypus management plane.

Core phases keep ``PyYAML`` as the only runtime dependency.  Configuration is
loaded from embedded defaults, ``config/defaults.yaml`` in the install root,
then an optional ``config/config.yaml`` override.  This keeps the Pi install
self-contained while still allowing operators to change names, PINs and the
Bluetooth network without editing Python.
"""

import os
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
    "wifi": {
        "enabled": True,
        "interface": "wlan0",
        "bridge": "br1",
        "address": "10.43.0.1/24",
        "dhcp_start": "10.43.0.2",
        "dhcp_end": "10.43.0.50",
        "dhcp_netmask": "255.255.255.0",
        "dhcp_lease": "24h",
        "ssid": "",
        "psk": "",
        "channel": 6,
        "country": "US",
        "client_isolation": True,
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
class WifiConfig:
    """Settings used by the optional Wi-Fi AP fallback."""

    enabled: bool = True
    interface: str = "wlan0"
    bridge: str = "br1"
    address: str = "10.43.0.1/24"
    dhcp_start: str = "10.43.0.2"
    dhcp_end: str = "10.43.0.50"
    dhcp_netmask: str = "255.255.255.0"
    dhcp_lease: str = "24h"
    ssid: str = ""
    psk: str = ""
    channel: int = 6
    country: str = "US"
    client_isolation: bool = True
    root: Path = field(init=False, default_factory=lambda: Path(DEFAULT_INSTALL_ROOT))
    state_dir: Path = field(
        init=False, default_factory=lambda: Path("/opt/platypus/state/wifi")
    )

    @property
    def host(self) -> str:
        return host_from_address(self.address)


@dataclass
class WebConfig:
    """Settings used by the management web server."""

    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8080
    auth_enabled: bool = True
    user: str = "platypus"
    pin: str = "123456"


@dataclass
class DisplayConfig:
    """Optional Waveshare e-Paper status display (see docs/e-paper-display.md)."""

    enabled: bool = False
    model: str = "epd2in13_V2"
    interval: float = 5.0


@dataclass
class Config:
    """Merged Platypus configuration."""

    root: Path = Path(DEFAULT_INSTALL_ROOT)
    raw: Dict[str, Any] = field(default_factory=lambda: dict(EMBEDDED_DEFAULTS))
    bluetooth: BluetoothConfig = field(default_factory=BluetoothConfig)
    wifi: WifiConfig = field(default_factory=WifiConfig)
    web: WebConfig = field(default_factory=WebConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        paths = runtime_paths(self.root)
        self.bluetooth.state_dir = paths.bluetooth_dir
        self.wifi.root = self.root
        self.wifi.state_dir = paths.wifi_dir
        if self.web.port in (None, 0):
            self.web.port = self.bluetooth.web_port

    def web_host(self) -> str:
        """Resolve the configured web bind host."""

        if not self.web.host or self.web.host in {"auto", "bluetooth", "bt"}:
            return self.bluetooth.host
        return self.web.host

    def web_url(self) -> str:
        host = self.web_host()
        # 0.0.0.0 is a bind address, not a useful client URL.  Show the
        # Bluetooth bridge address so the documented PAN URL still works while
        # the same process also serves the Wi-Fi fallback subnet.
        display_host = self.bluetooth.host if host in {"0.0.0.0", "::"} else host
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
    wifi = merged.get("wifi") or {}
    web = merged.get("web") or {}
    display = merged.get("display") or {}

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
        wifi=WifiConfig(
            enabled=bool(wifi.get("enabled", True)),
            interface=str(wifi.get("interface", "wlan0")),
            bridge=str(wifi.get("bridge", "br1")),
            address=str(wifi.get("address", "10.43.0.1/24")),
            dhcp_start=str(wifi.get("dhcp_start", "10.43.0.2")),
            dhcp_end=str(wifi.get("dhcp_end", "10.43.0.50")),
            dhcp_netmask=str(wifi.get("dhcp_netmask", "255.255.255.0")),
            dhcp_lease=str(wifi.get("dhcp_lease", "24h")),
            ssid=str(wifi.get("ssid", "") or ""),
            psk=str(wifi.get("psk", "") or ""),
            channel=int(wifi.get("channel", 6)),
            country=str(wifi.get("country", "US") or "US"),
            client_isolation=bool(wifi.get("client_isolation", True)),
        ),
        web=WebConfig(
            enabled=bool(web.get("enabled", True)),
            host=str(web.get("host", "0.0.0.0") or "0.0.0.0"),
            port=int(web.get("port", bluetooth.get("web_port", 8080))),
            auth_enabled=bool(web.get("auth_enabled", True)),
            user=str(web.get("user", "platypus")),
            pin=str(web.get("pin", bluetooth.get("pin", "123456"))),
        ),
        display=DisplayConfig(
            enabled=bool(display.get("enabled", False)),
            model=str(display.get("model", "epd2in13_V2") or "epd2in13_V2"),
            interval=max(1.0, float(display.get("interval", 5.0))),
        ),
    )


def save_config_value(
    root: Union[str, Path], section: str, key: str, value: Any
) -> Path:
    """Persist one value in ``config/config.yaml`` with owner-only permissions."""

    path = Path(root) / "config" / "config.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _read_yaml(path)
    current = data.get(section)
    if current is None:
        current = {}
    if not isinstance(current, dict):
        raise ValueError(f"config section {section!r} is not a mapping")
    current[key] = value
    data[section] = current

    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    os.replace(temporary, path)
    path.chmod(0o600)
    return path
