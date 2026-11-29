import os
import subprocess
from pathlib import Path

import pytest

from platypus.bluetooth import BluetoothError, BluetoothManager
from platypus.config import load_config

HCI_OUTPUT = (
    "hci0:\n"
    "\tBD Address: B8:27:EB:31:AB:28\n"
    "\tUP RUNNING PSCAN ISCAN\n"
    "\tName: 'Platypus-AB28'\n"
)


class FakeRunner:
    def __init__(self, *, link_exists: bool = True, fail_up: bool = False) -> None:
        self.commands = []
        self.processes = []
        self.agent_stops = []
        self.link_exists = link_exists
        self.fail_up = fail_up
        self.properties = {"Discoverable": True, "Pairable": True}

    def __call__(self, argv):
        argv = list(argv)
        self.commands.append(argv)
        if argv[:3] == ["hciconfig", "-a", "hci0"]:
            return subprocess.CompletedProcess(argv, 0, HCI_OUTPUT, "")
        if argv[:3] == ["hciconfig", "hci0", "up"]:
            if self.fail_up:
                return subprocess.CompletedProcess(argv, 5, "", "rfkill blocked")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if argv[:2] == ["ip", "-o"] and "link" in argv and "show" in argv:
            code = 0 if self.link_exists else 1
            output = "3: br0: <UP> state UP" if self.link_exists else ""
            return subprocess.CompletedProcess(argv, code, output, "")
        if argv[:3] == ["ip", "-o", "-4"]:
            return subprocess.CompletedProcess(argv, 0, "3: br0 inet 10.42.0.1/24", "")
        if len(argv) >= 7 and argv[:4] == ["busctl", "--system", "get-property", "org.bluez"]:
            value = self.properties.get(argv[6], False)
            return subprocess.CompletedProcess(argv, 0, f"b {str(value).lower()}\n", "")
        if len(argv) >= 9 and argv[:4] == ["busctl", "--system", "set-property", "org.bluez"]:
            self.properties[argv[6]] = argv[8] == "true"
            return subprocess.CompletedProcess(argv, 0, "", "")
        if "bt-network" in argv:
            self.processes.append("bt-network --daemon --server nap br0")
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")


def make_manager(tmp_path: Path, **kwargs):
    config = load_config(tmp_path).bluetooth
    runner = FakeRunner(**kwargs)
    manager = BluetoothManager(
        config,
        runner=runner,
        process_scan=lambda: list(runner.processes),
        sleep_fn=lambda _seconds: None,
        rfkill_root=tmp_path / "rfkill",
        pan_pid_scan=lambda bridge: [],
        agent_launcher=lambda: 987654,
        agent_stopper=runner.agent_stops.append,
        agent_available=True,
        pid_exists=lambda _pid: True,
    )
    return manager, runner


def test_status_parses_adapter_and_bridge_state(tmp_path: Path):
    manager, _runner = make_manager(tmp_path)

    status = manager.status()

    assert status.up is True
    assert status.discoverable is True
    assert status.pairable is True
    assert status.address == "B8:27:EB:31:AB:28"
    assert status.name == "Platypus-AB28"
    assert status.bridge_address == "10.42.0.1/24"
    assert "PAN server" in status.render()


def test_status_uses_bluez_pairable_property(tmp_path: Path):
    manager, runner = make_manager(tmp_path)
    runner.properties["Pairable"] = False

    status = manager.status()

    assert status.pairable is False
    assert status.discoverable is True


def test_status_reports_authorization_agent(tmp_path: Path):
    manager, _runner = make_manager(tmp_path)
    pid_file = tmp_path / "state" / "bluetooth" / "bt-agent.pid"
    pid_file.parent.mkdir(parents=True)
    pid_file.write_text("987654", encoding="utf-8")

    assert manager.status().auth_agent is True


def test_device_name_uses_adapter_suffix(tmp_path: Path):
    manager, _runner = make_manager(tmp_path)

    assert manager.device_name() == "Platypus-AB28"


def test_configure_adapter_sets_name_and_piscan(tmp_path: Path):
    manager, runner = make_manager(tmp_path)

    assert manager.configure_adapter() == "Platypus-AB28"
    assert ["hciconfig", "hci0", "up"] in runner.commands
    assert ["hciconfig", "hci0", "name", "Platypus-AB28"] in runner.commands
    assert ["hciconfig", "hci0", "piscan"] in runner.commands
    assert ["busctl", "--system", "set-property", "org.bluez", "/org/bluez/hci0",
            "org.bluez.Adapter1", "Discoverable", "b", "true"] in runner.commands
    assert ["busctl", "--system", "set-property", "org.bluez", "/org/bluez/hci0",
            "org.bluez.Adapter1", "Pairable", "b", "true"] in runner.commands


def test_start_network_creates_bridge_and_writes_dnsmasq_config(tmp_path: Path):
    manager, runner = make_manager(tmp_path, link_exists=False)

    manager.start_network()

    assert ["ip", "link", "add", "name", "br0", "type", "bridge"] in runner.commands
    assert ["ip", "addr", "add", "10.42.0.1/24", "dev", "br0"] in runner.commands
    assert ["ip", "link", "set", "br0", "up"] in runner.commands
    assert ["bt-network", "--daemon", "--server", "nap", "br0"] in runner.commands
    assert manager.pan_registered() is True

    conf = (tmp_path / "state" / "bluetooth" / "dnsmasq.conf").read_text(encoding="utf-8")
    assert "interface=br0" in conf
    assert "dhcp-range=10.42.0.2,10.42.0.50" in conf
    assert "port=0" in conf  # DHCP only; Pi OS usually owns port 53
    assert (tmp_path / "state" / "bluetooth" / "bt-agent.pid").read_text() == "987654"


def test_stop_network_stops_authorization_agent(tmp_path: Path):
    manager, runner = make_manager(tmp_path)
    pid_file = tmp_path / "state" / "bluetooth" / "bt-agent.pid"
    pid_file.parent.mkdir(parents=True)
    pid_file.write_text("987654", encoding="utf-8")

    manager.stop_network()

    assert runner.agent_stops == [987654]
    assert not pid_file.exists()


def test_set_device_trusted_sets_bluez_property(tmp_path: Path):
    manager, runner = make_manager(tmp_path)

    path = manager.set_device_trusted("18:1d:ea:8a:f1:0f")

    assert path == "/org/bluez/hci0/dev_18_1D_EA_8A_F1_0F"
    assert ["busctl", "--system", "set-property", "org.bluez", path,
            "org.bluez.Device1", "Trusted", "b", "true"] in runner.commands
    manager.set_device_trusted("18-1D-EA-8A-F1-0F", False)
    assert ["busctl", "--system", "set-property", "org.bluez", path,
            "org.bluez.Device1", "Trusted", "b", "false"] in runner.commands


def test_set_device_trusted_rejects_invalid_address(tmp_path: Path):
    manager, _runner = make_manager(tmp_path)

    with pytest.raises(BluetoothError, match="invalid Bluetooth address"):
        manager.set_device_trusted("not-a-mac")


def test_dnsmasq_can_be_configured_for_dns(tmp_path: Path):
    config = load_config(tmp_path).bluetooth
    config.dns_enabled = True
    manager = BluetoothManager(config, runner=FakeRunner())

    conf = manager._dnsmasq_config()

    assert "listen-address=10.42.0.1" in conf
    assert "address=/platypus/10.42.0.1" in conf
    assert "port=0" not in conf


def test_stop_network_unregisters_and_deletes_bridge(tmp_path: Path):
    manager, runner = make_manager(tmp_path)

    manager.stop_network()

    assert ["busctl", "--system", "call", "org.bluez", "/org/bluez/hci0",
            "org.bluez.NetworkServer1", "Unregister", "s", "nap"] in runner.commands
    assert ["ip", "link", "delete", "br0"] in runner.commands


def _write_rfkill_device(root: Path, *, name: str, hard: str, state: str) -> Path:
    entry = root / name
    entry.mkdir(parents=True)
    (entry / "type").write_text("bluetooth", encoding="utf-8")
    (entry / "hard").write_text(hard, encoding="utf-8")
    (entry / "state").write_text(state, encoding="utf-8")
    return entry


def test_stop_network_kills_the_nap_daemon(tmp_path: Path):
    config = load_config(tmp_path).bluetooth
    runner = FakeRunner()
    manager = BluetoothManager(
        config,
        runner=runner,
        process_scan=lambda: [],
        sleep_fn=lambda _seconds: None,
        pan_pid_scan=lambda bridge: [4242] if bridge == "br0" else [],
        rfkill_root=tmp_path / "rfkill",
    )

    manager.stop_network()

    assert ["kill", "4242"] in runner.commands


def test_soft_rfkill_block_is_cleared_and_up_is_retried(tmp_path: Path):
    config = load_config(tmp_path).bluetooth
    entry = _write_rfkill_device(tmp_path / "rfkill", name="rfkill0", hard="0", state="0")
    attempts = []

    def runner(argv):
        argv = list(argv)
        if argv[:3] == ["hciconfig", "-a", "hci0"]:
            return subprocess.CompletedProcess(argv, 0, HCI_OUTPUT, "")
        if argv[:3] == ["hciconfig", "hci0", "up"]:
            attempts.append(argv)
            if len(attempts) == 1:
                return subprocess.CompletedProcess(argv, 5, "", "rfkill blocked")
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    manager = BluetoothManager(config, runner=runner, rfkill_root=tmp_path / "rfkill")

    assert manager.configure_adapter() == "Platypus-AB28"
    assert len(attempts) == 2
    assert entry.joinpath("state").read_text() == "1"


def test_hard_rfkill_block_is_not_overridden(tmp_path: Path):
    config = load_config(tmp_path).bluetooth
    entry = _write_rfkill_device(tmp_path / "rfkill", name="rfkill0", hard="1", state="0")

    def runner(argv):
        return subprocess.CompletedProcess(list(argv), 5, "", "rfkill blocked")

    manager = BluetoothManager(config, runner=runner, rfkill_root=tmp_path / "rfkill")

    with pytest.raises(BluetoothError, match="rfkill blocked"):
        manager.configure_adapter()
    assert entry.joinpath("state").read_text() == "0"


def test_dhcp_running_checks_the_tracked_process(tmp_path: Path):
    manager, _runner = make_manager(tmp_path)
    pid_file = tmp_path / "state" / "bluetooth" / "dnsmasq.pid"
    pid_file.parent.mkdir(parents=True, exist_ok=True)

    # A real process whose cmdline contains "dnsmasq" and "br0" stands in for
    # the daemon; dnsmasq reads the bridge from its config file, not argv.
    process = subprocess.Popen(["bash", "-c", "sleep 30", "dnsmasq", "br0"])
    try:
        pid_file.write_text(str(process.pid), encoding="utf-8")
        assert manager.dhcp_running() is True
    finally:
        process.terminate()
        process.wait(timeout=5)

    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    assert manager.dhcp_running() is False

    pid_file.write_text("99999999", encoding="utf-8")
    assert manager.dhcp_running() is False


def test_command_failure_raises_bluetooth_error(tmp_path: Path):
    manager, _runner = make_manager(tmp_path, fail_up=True)

    with pytest.raises(BluetoothError, match="rfkill blocked"):
        manager.configure_adapter()
