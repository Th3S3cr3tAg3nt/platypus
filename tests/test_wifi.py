import subprocess
from pathlib import Path

import pytest

from platypus.config import load_config
from platypus.wifi import WifiError, WifiManager


class FakeRunner:
    def __init__(self, *, bridge_exists=False) -> None:
        self.commands = []
        self.bridge_exists = bridge_exists
        self._pid_files = {}

    def __call__(self, argv):
        command = list(argv)
        self.commands.append(command)
        if command[:3] == ["ip", "-o", "link"]:
            return subprocess.CompletedProcess(
                command, 0 if self.bridge_exists else 1, "", ""
            )
        if command[:3] == ["ip", "link", "add"]:
            self.bridge_exists = True
        if command[:3] == ["ip", "-o", "-4"]:
            return subprocess.CompletedProcess(
                command, 0, "2: br1    inet 10.43.0.1/24 scope global br1\n", ""
            )
        if any("hostapd" in str(part) for part in command):
            pid_file = Path(command[command.index("-P") + 1])
            pid_file.write_text("4242\n", encoding="utf-8")
            self._pid_files[4242] = True
        if any("dnsmasq" in str(part) for part in command):
            conf_arg = next(part for part in command if str(part).startswith("--conf-file="))
            # The manager writes the pid path into dnsmasq.conf.
            conf_path = Path(str(conf_arg).split("=", 1)[1])
            pid_line = next(
                line.split("=", 1)[1]
                for line in conf_path.read_text(encoding="utf-8").splitlines()
                if line.startswith("pid-file=")
            )
            Path(pid_line).write_text("4243\n", encoding="utf-8")
            self._pid_files[4243] = True
        if command and command[0] == "kill":
            self._pid_files[int(command[1])] = False
        return subprocess.CompletedProcess(command, 0, "", "")


def pid_exists(pid):
    return pid in {4242, 4243}


def no_sleep(_seconds):
    return None


def manager_for(tmp_path: Path, runner=None):
    config = load_config(tmp_path)
    return WifiManager(
        config.wifi,
        runner=runner or FakeRunner(),
        pid_exists=pid_exists,
        sleep_fn=no_sleep,
    )


def test_config_defaults_include_isolated_wifi_ap(tmp_path: Path):
    config = load_config(tmp_path)

    assert config.wifi.enabled is True
    assert config.wifi.interface == "wlan0"
    assert config.wifi.bridge == "br1"
    assert config.wifi.address == "10.43.0.1/24"
    assert config.wifi.client_isolation is True
    assert config.web.host == "0.0.0.0"


def test_ensure_psk_generates_persists_and_reuses(tmp_path: Path):
    manager = manager_for(tmp_path)

    first = manager.ensure_psk()
    assert 8 <= len(first) <= 63
    config_file = tmp_path / "config" / "config.yaml"
    assert config_file.is_file()
    assert "psk" in config_file.read_text(encoding="utf-8")

    reloaded = manager_for(tmp_path)
    assert reloaded.ensure_psk() == first
    assert reloaded.ensure_psk(regenerate=True) != first


def test_set_psk_validates_length(tmp_path: Path):
    manager = manager_for(tmp_path)

    with pytest.raises(WifiError, match="8-63"):
        manager.set_psk("short")

    assert manager.set_psk("a-long-passphrase") == "a-long-passphrase"


def test_hostapd_config_uses_wpa2_isolation_and_generated_ssid(tmp_path: Path):
    manager = manager_for(tmp_path)
    manager.config.state_dir.mkdir(parents=True, exist_ok=True)

    conf = manager._hostapd_config(manager.ssid(), "a-long-passphrase")

    assert "bridge=br1" in conf
    assert "wpa=2" in conf
    assert "wpa_key_mgmt=WPA-PSK" in conf
    assert "ap_isolate=1" in conf
    assert "Platypus-AP-" in conf


def test_dnsmasq_config_is_dhcp_only_on_ap_bridge(tmp_path: Path):
    manager = manager_for(tmp_path)

    conf = manager._dnsmasq_config()

    assert "interface=br1" in conf
    assert "port=0" in conf
    assert "dhcp-range=10.43.0.2,10.43.0.50" in conf


def test_start_creates_bridge_and_starts_daemons(tmp_path: Path):
    runner = FakeRunner()
    manager = manager_for(tmp_path, runner)

    status = manager.start()

    assert ["ip", "link", "add", "name", "br1", "type", "bridge"] in runner.commands
    assert ["ip", "addr", "add", "10.43.0.1/24", "dev", "br1"] in runner.commands
    assert any(any("hostapd" in str(part) for part in command) for command in runner.commands)
    assert any(any("dnsmasq" in str(part) for part in command) for command in runner.commands)
    assert status.bridge_up is True
    assert status.hostapd_running is True
    assert status.dhcp_running is True
    assert status.bridge_address == "10.43.0.1/24"
    assert (manager.config.state_dir / "hostapd.conf").stat().st_mode & 0o777 == 0o600


def test_start_refuses_when_disabled(tmp_path: Path):
    manager = manager_for(tmp_path)
    manager.config.enabled = False

    with pytest.raises(WifiError, match="disabled"):
        manager.start()


def test_stop_kills_daemons_and_deletes_bridge(tmp_path: Path):
    manager = manager_for(tmp_path)
    manager.config.state_dir.mkdir(parents=True, exist_ok=True)
    (manager.config.state_dir / "hostapd.pid").write_text("4242\n", encoding="utf-8")
    (manager.config.state_dir / "dnsmasq.pid").write_text("4243\n", encoding="utf-8")

    manager.stop()

    assert ["kill", "4242"] in manager.runner.commands
    assert ["kill", "4243"] in manager.runner.commands
    assert ["ip", "link", "delete", "br1"] in manager.runner.commands
    assert not (manager.config.state_dir / "hostapd.pid").exists()
    assert not (manager.config.state_dir / "dnsmasq.pid").exists()


def test_status_render_shows_psk_and_bridge(tmp_path: Path):
    manager = manager_for(tmp_path)
    manager.config.psk = "a-long-passphrase"

    rendered = manager.status().render()

    assert "Wi-Fi AP:" in rendered
    assert "PSK       : a-long-passphrase" in rendered
    assert "Bridge    : br1" in rendered
