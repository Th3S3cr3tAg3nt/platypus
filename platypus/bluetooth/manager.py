"""Bluetooth adapter and PAN setup for the management plane.

The manager intentionally shells out to the small, well-known BlueZ and
iproute2 command-line tools instead of adding a D-Bus dependency.  Every
command is injectable so unit tests can exercise configuration and teardown
without touching a real adapter.
"""

import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..config import BluetoothConfig
from .errors import BluetoothError

CommandRunner = Callable[[List[str]], Any]
ProcessScanner = Callable[[], List[str]]
PanPidScanner = Callable[[str], List[int]]
AgentLauncher = Callable[[], int]
AgentStopper = Callable[[int], None]
PidChecker = Callable[[int], bool]


def _default_runner(argv: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _proc_cmdline(cmdline: Path) -> str:
    try:
        return cmdline.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return ""


def _default_process_scan() -> List[str]:
    return [
        command
        for command in (
            _proc_cmdline(cmdline) for cmdline in Path("/proc").glob("[0-9]*/cmdline")
        )
        if command
    ]


def _default_pan_pid_scan(bridge: str) -> List[int]:
    pids: List[int] = []
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        command = _proc_cmdline(cmdline)
        if (
            "bt-network" in command
            and bridge in command
            and "nap" in command
            and ("--server" in command or "-s" in command)
        ):
            try:
                pids.append(int(cmdline.parent.name))
            except ValueError:
                continue
    return pids


def _default_agent_launcher() -> int:
    """Start a headless BlueZ agent that auto-authorizes PAN services."""

    process = subprocess.Popen(
        ["/bin/sh", "-c", "yes | bt-agent -c NoInputNoOutput"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return process.pid


def _default_pid_exists(pid: int) -> bool:
    return Path(f"/proc/{pid}").exists()


def _default_agent_stopper(pid: int) -> None:
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except ProcessLookupError:
        return
    except PermissionError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
    time.sleep(0.2)
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


@dataclass
class BluetoothStatus:
    """Read-only snapshot of adapter, PAN and DHCP state."""

    adapter: str
    address: str = ""
    name: str = ""
    up: bool = False
    discoverable: bool = False
    pairable: bool = False
    pan_registered: bool = False
    auth_agent: bool = False
    bridge: str = "br0"
    bridge_address: str = ""
    bridge_up: bool = False
    dhcp_running: bool = False

    def render(self) -> str:
        lines = [
            f"  Adapter       : {self.adapter}",
            f"  Address       : {self.address or '(unknown)'}",
            f"  Name          : {self.name or '(unknown)'}",
            f"  Powered       : {'yes' if self.up else 'no'}",
            f"  Discoverable  : {'yes' if self.discoverable else 'no'}",
            f"  Pairable      : {'yes' if self.pairable else 'no'}",
            f"  PAN server    : {'registered' if self.pan_registered else 'not registered'}",
            f"  Auth agent    : {'running' if self.auth_agent else 'stopped'}",
            f"  Bridge        : {self.bridge} ({'up' if self.bridge_up else 'down'})",
            f"  Bridge IP     : {self.bridge_address or '(none)'}",
            f"  DHCP/DNS      : {'running' if self.dhcp_running else 'stopped'}",
        ]
        return "\n".join(lines)


class BluetoothManager:
    """Configure the local Bluetooth adapter and a private PAN bridge."""

    def __init__(
        self,
        config: BluetoothConfig,
        *,
        runner: Optional[CommandRunner] = None,
        process_scan: Optional[ProcessScanner] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        rfkill_root: Optional[Path] = None,
        pan_pid_scan: Optional[PanPidScanner] = None,
        agent_launcher: Optional[AgentLauncher] = None,
        agent_stopper: Optional[AgentStopper] = None,
        agent_available: Optional[bool] = None,
        pid_exists: Optional[PidChecker] = None,
    ) -> None:
        self.config = config
        self.runner = runner or _default_runner
        self.process_scan = process_scan or _default_process_scan
        self.sleep_fn = sleep_fn
        self.rfkill_root = rfkill_root or Path("/sys/class/rfkill")
        self.pan_pid_scan = pan_pid_scan or _default_pan_pid_scan
        self.agent_launcher = agent_launcher or _default_agent_launcher
        self.agent_stopper = agent_stopper or _default_agent_stopper
        self.agent_available = (
            bool(shutil.which("bt-agent")) if agent_available is None else agent_available
        )
        self.pid_exists = pid_exists or _default_pid_exists

    # -- command helpers ------------------------------------------------
    def _run(self, argv: Sequence[str]) -> Any:
        try:
            result = self.runner(list(argv))
        except (OSError, subprocess.SubprocessError) as exc:
            return subprocess.CompletedProcess(list(argv), 127, "", str(exc))
        if result is None:
            return subprocess.CompletedProcess(list(argv), 127, "", "no result")
        return result

    def _require_success(self, argv: Sequence[str], result: Any) -> Any:
        if getattr(result, "returncode", 127) == 0:
            return result
        error = str(getattr(result, "stderr", "") or "").strip()
        raise BluetoothError(
            f"command failed ({' '.join(argv)}): {error or 'exit ' + str(result.returncode)}"
        )

    def _checked(self, argv: Sequence[str]) -> Any:
        return self._require_success(argv, self._run(argv))

    def _adapter_path(self) -> str:
        return f"/org/bluez/{self.config.adapter}"

    def _set_adapter_property(self, name: str, value: bool) -> None:
        """Set a BlueZ Adapter1 property; hciconfig scan flags are not enough."""

        self._checked(
            [
                "busctl",
                "--system",
                "set-property",
                "org.bluez",
                self._adapter_path(),
                "org.bluez.Adapter1",
                name,
                "b",
                "true" if value else "false",
            ]
        )

    def _adapter_bool_property(self, name: str, fallback: bool) -> bool:
        result = self._run(
            [
                "busctl",
                "--system",
                "get-property",
                "org.bluez",
                self._adapter_path(),
                "org.bluez.Adapter1",
                name,
            ]
        )
        if getattr(result, "returncode", 127) != 0:
            return fallback
        output = str(getattr(result, "stdout", "")).strip().lower()
        if output.endswith("true"):
            return True
        if output.endswith("false"):
            return False
        return fallback

    # -- authorization agent --------------------------------------------
    @property
    def agent_pid_file(self) -> Path:
        return self.config.state_dir / "bt-agent.pid"

    def agent_pid(self) -> Optional[int]:
        try:
            return int(self.agent_pid_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def agent_running(self) -> bool:
        pid = self.agent_pid()
        return pid is not None and self.pid_exists(pid)

    def start_agent(self) -> bool:
        """Start bt-agent so paired clients can use the NAP without manual trust."""

        if not self.agent_available:
            return False
        if self.agent_running():
            return True
        pid = int(self.agent_launcher())
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        self.agent_pid_file.write_text(str(pid), encoding="utf-8")
        return True

    def stop_agent(self) -> None:
        pid = self.agent_pid()
        if pid is None:
            return
        if self.pid_exists(pid):
            self.agent_stopper(pid)
        self.agent_pid_file.unlink(missing_ok=True)

    # -- paired device trust ---------------------------------------------
    def set_device_trusted(self, address: str, trusted: bool = True) -> str:
        """Set BlueZ `Trusted` on a paired device; return its D-Bus path.

        The authorization agent removes the need for this during normal PAN
        setup, but explicit trust helps with automatic reconnects and recovery
        when an older install has no agent running.
        """

        normalized = address.strip().replace("-", ":").upper()
        if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", normalized):
            raise BluetoothError(f"invalid Bluetooth address: {address}")
        device_path = f"{self._adapter_path()}/dev_{normalized.replace(':', '_')}"
        self._checked(
            [
                "busctl",
                "--system",
                "set-property",
                "org.bluez",
                device_path,
                "org.bluez.Device1",
                "Trusted",
                "b",
                "true" if trusted else "false",
            ]
        )
        return device_path

    def _unblock_soft_rfkill(self) -> bool:
        """Clear software-only Bluetooth blocks; never override a hard block."""

        changed = False
        if not self.rfkill_root.is_dir():
            return changed
        for entry in sorted(self.rfkill_root.glob("rfkill*")):
            try:
                if (entry / "type").read_text(encoding="utf-8").strip() != "bluetooth":
                    continue
                if (entry / "hard").read_text(encoding="utf-8").strip() != "0":
                    continue
                if (entry / "state").read_text(encoding="utf-8").strip() == "0":
                    (entry / "state").write_text("1", encoding="utf-8")
                    changed = True
            except OSError:
                continue
        return changed

    # -- status ---------------------------------------------------------
    def status(self) -> BluetoothStatus:
        output = str(getattr(self._run(["hciconfig", "-a", self.config.adapter]), "stdout", ""))
        address_match = re.search(r"BD Address:\s*([0-9A-Fa-f:]+)", output)
        name_match = re.search(r"^\s*Name:\s*['\"]?([^'\"\n]+?)['\"]?\s*$", output, re.MULTILINE)
        flags = output.upper()
        up = bool(re.search(r"^\s*UP\b", output, re.MULTILINE))
        discoverable = "ISCAN" in flags or "DISCOVERABLE" in flags or "PSCAN" in flags
        pairable = "PSCAN" in flags or "PAIRABLE" in flags
        # BlueZ keeps its own Discoverable/Pairable properties. hciconfig scan
        # flags alone do not reflect them on newer BlueZ releases.
        discoverable = self._adapter_bool_property("Discoverable", discoverable)
        pairable = self._adapter_bool_property("Pairable", pairable)

        bridge_out = str(
            getattr(self._run(["ip", "-o", "link", "show", self.config.bridge]), "stdout", "")
        )
        bridge_up = "UP" in bridge_out.upper()
        addr_out = str(
            getattr(self._run(["ip", "-o", "-4", "addr", "show", "dev", self.config.bridge]), "stdout", "")
        )
        addr_match = re.search(r"\binet\s+(\S+)", addr_out)

        return BluetoothStatus(
            adapter=self.config.adapter,
            address=address_match.group(1) if address_match else "",
            name=name_match.group(1).strip() if name_match else "",
            up=up,
            discoverable=discoverable,
            pairable=pairable,
            pan_registered=self.pan_registered(),
            auth_agent=self.agent_running(),
            bridge=self.config.bridge,
            bridge_address=addr_match.group(1) if addr_match else "",
            bridge_up=bridge_up,
            dhcp_running=self.dhcp_running(),
        )

    def pan_registered(self) -> bool:
        for command in self.process_scan():
            if "bt-network" in command and "--server" in command and "nap" in command:
                return True
            if "bt-network" in command and "-s" in command and "nap" in command:
                return True
        return False

    def dhcp_pid(self) -> Optional[int]:
        pid_file = self.config.state_dir / "dnsmasq.pid"
        try:
            return int(pid_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def dhcp_running(self) -> bool:
        pid = self.dhcp_pid()
        if pid is None:
            return False
        pid_file = Path(f"/proc/{pid}/cmdline")
        try:
            command = pid_file.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            return False
        # The bridge is configured in dnsmasq.conf, not passed on the command
        # line, so the tracked pid is the authoritative check here.
        return "dnsmasq" in command

    # -- adapter --------------------------------------------------------
    def device_name(self) -> str:
        """Return a stable, human-readable Bluetooth name."""

        if self.config.name:
            return self.config.name
        status = self.status()
        suffix = ""
        address = status.address.replace(":", "")
        if len(address) >= 4:
            suffix = address[-4:].upper()
        if not suffix:
            machine_id = Path("/etc/machine-id")
            try:
                suffix = machine_id.read_text(encoding="utf-8").strip()[:4]
            except OSError:
                suffix = "0000"
        prefix = re.sub(r"[^A-Za-z0-9_-]+", "-", self.config.name_prefix).strip("-") or "Platypus"
        suffix = re.sub(r"[^A-Za-z0-9]+", "", suffix) or "0000"
        return f"{prefix}-{suffix}"

    def configure_adapter(self) -> str:
        """Bring up the adapter, set its name and discovery mode."""

        if not self.config.enabled:
            raise BluetoothError("Bluetooth is disabled in config")
        name = self.device_name()
        up = ["hciconfig", self.config.adapter, "up"]
        result = self._run(up)
        if getattr(result, "returncode", 0) != 0 and self._unblock_soft_rfkill():
            result = self._run(up)
        self._require_success(up, result)
        self._checked(["hciconfig", self.config.adapter, "name", name])
        if self.config.discoverable and self.config.pairable:
            scan = "piscan"
        elif self.config.discoverable:
            scan = "iscan"
        elif self.config.pairable:
            scan = "pscan"
        else:
            scan = "noscan"
        self._checked(["hciconfig", self.config.adapter, scan])
        self._set_adapter_property("Discoverable", self.config.discoverable)
        self._set_adapter_property("Pairable", self.config.pairable)
        return name

    # -- PAN ------------------------------------------------------------
    def start_network(self) -> BluetoothStatus:
        """Create the bridge, register a NAP server and start DHCP/DNS."""

        name = self.configure_adapter()
        self.start_agent()
        bridge = self.config.bridge
        link = self._run(["ip", "-o", "link", "show", bridge])
        if getattr(link, "returncode", 1) != 0:
            self._checked(["ip", "link", "add", "name", bridge, "type", "bridge"])
        self._run(["ip", "addr", "flush", "dev", bridge])
        self._checked(["ip", "addr", "add", self.config.address, "dev", bridge])
        self._checked(["ip", "link", "set", bridge, "up"])

        if not self.pan_registered():
            self._checked(["bt-network", "--daemon", "--server", "nap", bridge])
            for _ in range(10):
                if self.pan_registered():
                    break
                self.sleep_fn(0.1)

        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        conf = self.config.state_dir / "dnsmasq.conf"
        conf.write_text(self._dnsmasq_config(), encoding="utf-8")
        if not self.dhcp_running():
            dnsmasq = shutil.which("dnsmasq") or "/usr/sbin/dnsmasq"
            self._checked([dnsmasq, f"--conf-file={conf}"])

        status = self.status()
        status.name = status.name or name
        return status

    def stop_network(self) -> None:
        """Unregister the PAN server, stop DHCP and remove the bridge."""

        adapter_path = f"/org/bluez/{self.config.adapter}"
        self._run(
            [
                "busctl",
                "--system",
                "call",
                "org.bluez",
                adapter_path,
                "org.bluez.NetworkServer1",
                "Unregister",
                "s",
                "nap",
            ]
        )
        pid = self.dhcp_pid()
        if pid is not None:
            if Path(f"/proc/{pid}").exists():
                self._run(["kill", str(pid)])
            (self.config.state_dir / "dnsmasq.pid").unlink(missing_ok=True)
        # bt-network forks after registration, so a single scan can miss the
        # surviving daemon. Retry until nothing for our bridge remains.
        for attempt in range(10):
            pan_pids = self.pan_pid_scan(self.config.bridge)
            if not pan_pids:
                break
            signal = ["-9"] if attempt >= 3 else []
            self._run(["kill", *signal, *[str(pid) for pid in pan_pids]])
            self.sleep_fn(0.2)
        self._run(["ip", "link", "set", self.config.bridge, "down"])
        self._run(["ip", "link", "delete", self.config.bridge])
        self.stop_agent()

    # -- helpers --------------------------------------------------------
    def _dnsmasq_config(self) -> str:
        cfg = self.config
        host = cfg.host
        lines = [
            f"interface={cfg.bridge}",
            "bind-interfaces",
            "no-resolv",
            # DHCP only by default: Pi OS often already owns port 53 on 0.0.0.0.
            "port=0" if not cfg.dns_enabled else f"listen-address={host}",
            f"dhcp-range={cfg.dhcp_start},{cfg.dhcp_end},{cfg.dhcp_netmask},{cfg.dhcp_lease}",
            "dhcp-authoritative",
            f"dhcp-leasefile={cfg.state_dir / 'dnsmasq.leases'}",
            f"pid-file={cfg.state_dir / 'dnsmasq.pid'}",
        ]
        if cfg.dns_enabled:
            lines.extend(
                [
                    f"address=/platypus/{host}",
                    f"address=/platypus.local/{host}",
                ]
            )
        return "\n".join(lines + [""])
