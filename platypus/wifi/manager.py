"""Hostapd/DHCP management for the optional Wi-Fi AP fallback.

The AP is deliberately isolated from the Bluetooth PAN: it uses its own bridge
and subnet, runs only on demand, and never forwards traffic between networks.
Commands are injectable so the lifecycle can be tested without hostapd, wlan0
or root privileges.
"""

import re
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from ..config import WifiConfig, host_from_address, save_config_value
from .errors import WifiError

CommandRunner = Callable[[Sequence[str]], Any]
PidChecker = Callable[[int], bool]
Sleeper = Callable[[float], None]


def _default_runner(argv: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _default_pid_exists(pid: int) -> bool:
    return Path(f"/proc/{pid}").exists()


@dataclass
class WifiStatus:
    """Read-only snapshot of the optional Wi-Fi AP."""

    interface: str
    ssid: str
    bridge: str
    bridge_address: str = ""
    bridge_up: bool = False
    hostapd_running: bool = False
    dhcp_running: bool = False
    security: str = "WPA2-PSK"
    psk: str = ""

    def render(self, *, show_psk: bool = True) -> str:
        """Render a status block.

        The operator CLI wants the passphrase; the web UI must not put it in
        HTML, so callers can opt out explicitly.
        """

        if show_psk:
            psk_line = f"  PSK       : {self.psk or '(not generated)'}"
        else:
            psk_line = f"  PSK       : {'configured' if self.psk else '(not generated)'}"
        return "\n".join(
            [
                f"Wi-Fi AP: {self.ssid}",
                f"  Interface : {self.interface}",
                f"  Bridge    : {self.bridge} ({'up' if self.bridge_up else 'down'})",
                f"  Bridge IP : {self.bridge_address or '(none)'}",
                f"  Hostapd   : {'running' if self.hostapd_running else 'stopped'}",
                f"  DHCP      : {'running' if self.dhcp_running else 'stopped'}",
                f"  Security  : {self.security}",
                psk_line,
            ]
        )


class WifiManager:
    """Configure and control an isolated hostapd access point."""

    def __init__(
        self,
        config: WifiConfig,
        *,
        runner: Optional[CommandRunner] = None,
        pid_exists: Optional[PidChecker] = None,
        sleep_fn: Optional[Sleeper] = None,
    ) -> None:
        self.config = config
        self.runner = runner or _default_runner
        self.pid_exists = pid_exists or _default_pid_exists
        self.sleep_fn = sleep_fn or time.sleep

    # -- helpers --------------------------------------------------------
    def _run(self, argv: Sequence[str], *, check: bool = False) -> Any:
        command = list(argv)
        result = self.runner(command)
        if check and getattr(result, "returncode", 127) != 0:
            error = str(getattr(result, "stderr", "") or "").strip()
            raise WifiError(
                f"command failed ({' '.join(command)}): {error or 'exit ' + str(result.returncode)}"
            )
        return result

    @staticmethod
    def _quote(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _pid(self, filename: str) -> Optional[int]:
        try:
            return int((self.config.state_dir / filename).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def _process_running(self, filename: str) -> bool:
        pid = self._pid(filename)
        return pid is not None and self.pid_exists(pid)

    # -- identity and credentials --------------------------------------
    def ssid(self) -> str:
        """Return the configured SSID or a stable per-device default."""

        if self.config.ssid:
            return self.config.ssid
        machine_id = Path("/etc/machine-id")
        suffix = ""
        try:
            suffix = machine_id.read_text(encoding="utf-8").strip()[:4]
        except OSError:
            suffix = ""
        suffix = re.sub(r"[^A-Za-z0-9]+", "", suffix).upper() or "0000"
        return f"Platypus-AP-{suffix}"

    def set_psk(self, psk: str) -> str:
        """Validate and persist an operator-supplied WPA2 passphrase."""

        psk = str(psk).strip()
        if not 8 <= len(psk) <= 63:
            raise WifiError("Wi-Fi passphrase must be 8-63 characters")
        path = save_config_value(self.config.root, "wifi", "psk", psk)
        self.config.psk = psk
        path.chmod(0o600)
        return psk

    def ensure_psk(self, *, regenerate: bool = False) -> str:
        """Return the passphrase, generating and storing one if necessary."""

        if self.config.psk and not regenerate:
            if not 8 <= len(self.config.psk) <= 63:
                raise WifiError("configured Wi-Fi passphrase must be 8-63 characters")
            return self.config.psk
        return self.set_psk(secrets.token_urlsafe(12))

    # -- generated configuration ---------------------------------------
    def _hostapd_config(self, ssid: str, psk: str) -> str:
        cfg = self.config
        lines = [
            f"interface={cfg.interface}",
            f"bridge={cfg.bridge}",
            "driver=nl80211",
            f"ssid={self._quote(ssid)}",
            "hw_mode=g",
            f"channel={int(cfg.channel)}",
            f"country_code={cfg.country.upper()}",
            "auth_algs=1",
            "wpa=2",
            "wpa_key_mgmt=WPA-PSK",
            f"wpa_passphrase={self._quote(psk)}",
            "rsn_pairwise=CCMP",
        ]
        if cfg.client_isolation:
            lines.append("ap_isolate=1")
        return "\n".join(lines + [""])

    def _dnsmasq_config(self) -> str:
        cfg = self.config
        return "\n".join(
            [
                f"interface={cfg.bridge}",
                "bind-interfaces",
                "no-resolv",
                # DHCP only: never answer DNS or forward traffic to other networks.
                "port=0",
                f"dhcp-range={cfg.dhcp_start},{cfg.dhcp_end},{cfg.dhcp_netmask},{cfg.dhcp_lease}",
                "dhcp-authoritative",
                f"dhcp-leasefile={cfg.state_dir / 'dnsmasq.leases'}",
                f"pid-file={cfg.state_dir / 'dnsmasq.pid'}",
                "",
            ]
        )

    # -- status ---------------------------------------------------------
    def status(self) -> WifiStatus:
        cfg = self.config
        link = self._run(["ip", "-o", "link", "show", cfg.bridge])
        addr = self._run(["ip", "-o", "-4", "addr", "show", "dev", cfg.bridge])
        addr_match = re.search(r"\binet\s+(\S+)", str(getattr(addr, "stdout", "")))

        return WifiStatus(
            interface=cfg.interface,
            ssid=self.ssid(),
            bridge=cfg.bridge,
            bridge_address=addr_match.group(1) if addr_match else host_from_address(cfg.address),
            bridge_up=getattr(link, "returncode", 1) == 0,
            hostapd_running=self._process_running("hostapd.pid"),
            dhcp_running=self._process_running("dnsmasq.pid"),
            psk=cfg.psk,
        )

    # -- lifecycle ------------------------------------------------------
    def start(self) -> WifiStatus:
        """Create the AP bridge, start hostapd and start DHCP-only dnsmasq."""

        if not self.config.enabled:
            raise WifiError("Wi-Fi AP is disabled in config")
        psk = self.ensure_psk()
        ssid = self.ssid()
        cfg = self.config
        cfg.state_dir.mkdir(parents=True, exist_ok=True)

        hostapd_conf = cfg.state_dir / "hostapd.conf"
        hostapd_conf.write_text(self._hostapd_config(ssid, psk), encoding="utf-8")
        hostapd_conf.chmod(0o600)

        link = self._run(["ip", "-o", "link", "show", cfg.bridge])
        if getattr(link, "returncode", 1) != 0:
            self._run(["ip", "link", "add", "name", cfg.bridge, "type", "bridge"], check=True)
        self._run(["ip", "addr", "flush", "dev", cfg.bridge])
        self._run(["ip", "addr", "add", cfg.address, "dev", cfg.bridge], check=True)
        self._run(["ip", "link", "set", cfg.bridge, "up"], check=True)

        if not self._process_running("hostapd.pid"):
            hostapd = shutil.which("hostapd") or "/usr/sbin/hostapd"
            self._run(
                [hostapd, "-B", "-P", str(cfg.state_dir / "hostapd.pid"), str(hostapd_conf)],
                check=True,
            )
            for _ in range(10):
                if self._process_running("hostapd.pid"):
                    break
                self.sleep_fn(0.1)

        dnsmasq_conf = cfg.state_dir / "dnsmasq.conf"
        dnsmasq_conf.write_text(self._dnsmasq_config(), encoding="utf-8")
        if not self._process_running("dnsmasq.pid"):
            dnsmasq = shutil.which("dnsmasq") or "/usr/sbin/dnsmasq"
            self._run([dnsmasq, f"--conf-file={dnsmasq_conf}"], check=True)

        return self.status()

    def stop(self) -> None:
        """Stop hostapd/DHCP and remove the AP bridge."""

        cfg = self.config
        for filename in ("hostapd.pid", "dnsmasq.pid"):
            pid = self._pid(filename)
            if pid is not None:
                self._run(["kill", str(pid)])
                for _ in range(10):
                    if not self.pid_exists(pid):
                        break
                    self.sleep_fn(0.1)
            (cfg.state_dir / filename).unlink(missing_ok=True)
        self._run(["ip", "link", "set", cfg.interface, "down"])
        self._run(["ip", "link", "set", cfg.bridge, "down"])
        self._run(["ip", "link", "delete", cfg.bridge])
