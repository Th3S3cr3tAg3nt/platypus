import subprocess
from pathlib import Path

from platypus.bluetooth import BluetoothStatus
from platypus.cli import main
from platypus.deps import UpdateResult
from platypus.gadget.configfs import MemoryFS
from platypus.modes import write_staged_mode
from platypus.orchestrator import Orchestrator

REPO_MODES = Path(__file__).resolve().parents[1] / "modes"


def make_install_root(tmp_path: Path) -> Path:
    root = tmp_path / "install"
    (root / "modes").mkdir(parents=True)
    (root / "state").mkdir()
    (root / "state" / "arming.img").write_bytes(b"\0" * 16)
    for relative in (
        "stealth.yaml",
        "arming.yaml",
        "examples/hid_ecm.yaml",
        "examples/attack.yaml",
        "examples/loot_demo.yaml",
    ):
        source = REPO_MODES / relative
        target = root / "modes" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    repo_root = REPO_MODES.parent
    for relative in (
        "payloads/python/hello.py",
        "payloads/bash/hello.sh",
        "payloads/ducky/example.txt",
    ):
        source = repo_root / relative
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return root


def test_version_command(capsys):
    assert main(["--version"]) == 0
    assert "Platypus" in capsys.readouterr().out


def test_status_command_does_not_crash_without_configfs(capsys):
    assert main(["status"]) == 0
    output = capsys.readouterr().out
    assert "Platypus status" in output
    assert "Bluetooth UI" in output
    assert "USB gadget:" in output


def test_gadget_list(capsys):
    assert main(["gadget", "list"]) == 0
    output = capsys.readouterr().out
    assert "hid.usb0" in output
    assert "hid_only" in output


def test_gadget_plan_hid_only(capsys):
    assert main(["gadget", "plan", "hid_only"]) == 0
    output = capsys.readouterr().out
    assert "Dry-run plan" in output
    assert "0x1d6b" in output
    assert "hid.usb0" in output


def test_gadget_plan_with_function_list(capsys):
    assert main(["gadget", "plan", "--functions", "acm"]) == 0
    assert "acm.usb0" in capsys.readouterr().out


def test_gadget_plan_rejects_network_conflict(capsys):
    result = main(["gadget", "plan", "--functions", "ecm,rndis"])
    assert result == 1
    assert "multiple network functions" in capsys.readouterr().err


def test_mode_list_stage_and_staged(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["mode", "list", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "arming" in output
    assert "hid_ecm" in output
    assert "Staged for next boot: stealth (default)" in output
    assert str(root / "modes" / "staged") in output

    assert main(["mode", "stage", "arming", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "Staged mode set to 'arming'" in output
    assert (root / "modes" / "staged").read_text().strip() == "arming"

    assert main(["mode", "staged", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "Staged (next boot)" in output
    assert "Mode        : arming" in output
    assert str(root / "modes" / "staged") in output
    assert "Payload     : (none)" in output
    assert str(root / "state" / "staged_payload") in output

    assert main(["mode", "current", "--root", str(root)]) == 0
    assert capsys.readouterr().out.strip() == "(none)"

    assert main(["mode", "list", "--root", str(root)]) == 0
    assert "Staged for next boot: arming" in capsys.readouterr().out


def test_mode_reset_stages_stealth_and_clears_payload(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    write_staged_mode(root / "modes", "arming")
    (root / "state" / "staged_payload").write_text(
        "payloads/ducky/example.txt\n", encoding="utf-8"
    )

    assert main(["mode", "reset", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "reset to 'stealth'" in output
    assert "cleared" in output
    assert (root / "modes" / "staged").read_text().strip() == "stealth"
    assert not (root / "state" / "staged_payload").exists()


def test_mode_show_parses_metadata(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["mode", "show", "attack", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "Name        : attack" in output
    assert "USB         : hid, ecm" in output
    assert "Payloads    : 1" in output


def test_boot_defaults_to_stealth_mode(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    monkeypatch.setattr(
        "platypus.cli.Orchestrator",
        lambda install_root, **kwargs: Orchestrator(
            install_root,
            fs=MemoryFS(udcs=["ci-udc"]),
            udc="ci-udc",
            **kwargs,
        ),
    )

    assert main(["boot", "--root", str(root), "--no-payloads"]) == 0
    output = capsys.readouterr().out
    assert "Mode: stealth" in output
    assert "Functions    : (none)" in output


def test_boot_without_staged_mode_or_stealth_reports_error(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    (root / "modes" / "stealth.yaml").unlink()

    assert main(["boot", "--root", str(root)]) == 1
    assert "no staged mode" in capsys.readouterr().err


def test_payload_validate(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["payload", "validate", "payloads/ducky/example.txt", "--root", str(root)]) == 0
    assert "DuckyScript OK" in capsys.readouterr().out

    assert main(["payload", "validate", "missing.txt", "--root", str(root)]) == 1
    assert "does not exist" in capsys.readouterr().err


def test_cli_records_activity_log(tmp_path: Path):
    root = make_install_root(tmp_path)

    main(["payload", "validate", "payloads/ducky/example.txt", "--root", str(root)])
    main(["payload", "validate", "missing.txt", "--root", str(root)])

    lines = (root / "state" / "platypus.log").read_text(encoding="utf-8").splitlines()
    assert "CLI command=payload validate result=ok" in lines[0]
    assert "CLI command=payload validate result=error" in lines[1]


def test_payload_stage_unstage_and_staged(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(
        ["payload", "stage", "payloads/ducky/example.txt", "--root", str(root)]
    ) == 0
    assert "Staged for next boot" in capsys.readouterr().out
    assert (root / "state" / "staged_payload").read_text().strip() == (
        "payloads/ducky/example.txt"
    )

    assert main(["payload", "staged", "--root", str(root)]) == 0
    assert capsys.readouterr().out.strip() == "payloads/ducky/example.txt"

    assert main(["payload", "unstage", "--root", str(root)]) == 0
    assert "cleared" in capsys.readouterr().out
    assert not (root / "state" / "staged_payload").exists()

    assert main(["payload", "stage", "missing.txt", "--root", str(root)]) == 1
    assert "does not exist" in capsys.readouterr().err


def test_payload_stage_rejects_non_payload_extensions(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    (root / "payloads" / "README.md").write_text("# notes\n", encoding="utf-8")

    assert main(["payload", "stage", "README.md", "--root", str(root)]) == 1
    assert "unsupported payload extension" in capsys.readouterr().err


def test_payload_run_python(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    monkeypatch.setattr(
        "platypus.payloads.runners.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, stdout="ok"),
    )

    assert main(["payload", "run", "payloads/python/hello.py", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "[OK] python" in output
    assert "ok" in output


def test_boot_no_payloads_does_not_touch_hid(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    write_staged_mode(root / "modes", "attack")
    monkeypatch.setattr(
        "platypus.cli.Orchestrator",
        lambda install_root, **kwargs: Orchestrator(
            install_root,
            fs=MemoryFS(udcs=["ci-udc"]),
            udc="ci-udc",
            **kwargs,
        ),
    )

    assert main(["boot", "--root", str(root), "--no-payloads"]) == 0
    output = capsys.readouterr().out
    assert "defined (not run)" in output
    assert "switched" not in output
    assert (root / "modes" / "staged").read_text().strip() == "attack"


def test_bluetooth_status_command(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    class FakeManager:
        def __init__(self, config):
            self.config = config

        def device_name(self):
            return "Platypus-TEST"

        def status(self):
            return BluetoothStatus(
                adapter="hci0",
                address="AA:BB:CC:DD:EE:FF",
                name="Platypus-TEST",
                up=True,
                bridge="br0",
            )

    monkeypatch.setattr("platypus.cli.BluetoothManager", FakeManager)

    assert main(["bluetooth", "status", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "Bluetooth name: Platypus-TEST" in output
    assert "PAN server" in output
    assert "Web UI" in output


def test_bluetooth_network_start_command(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    calls = []

    class FakeManager:
        def __init__(self, config):
            self.config = config

        def start_network(self):
            calls.append("start")
            return BluetoothStatus(adapter="hci0", pan_registered=True, bridge_up=True)

        def stop_network(self):
            calls.append("stop")

    monkeypatch.setattr("platypus.cli.BluetoothManager", FakeManager)

    assert main(["bluetooth", "network", "start", "--root", str(root)]) == 0
    assert "Bluetooth PAN started" in capsys.readouterr().out
    assert calls == ["start"]

    assert main(["bluetooth", "network", "stop", "--root", str(root)]) == 0
    assert "Bluetooth PAN stopped" in capsys.readouterr().out
    assert calls == ["start", "stop"]


def test_bluetooth_trust_and_untrust_commands(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    calls = []

    class FakeManager:
        def __init__(self, config):
            self.config = config

        def set_device_trusted(self, address, trusted):
            calls.append((address, trusted))
            return f"/org/bluez/hci0/dev_{address.replace(':', '_')}"

    monkeypatch.setattr("platypus.cli.BluetoothManager", FakeManager)

    address = "18:1D:EA:8A:F1:0F"
    assert main(["bluetooth", "trust", address, "--root", str(root)]) == 0
    assert "trusted" in capsys.readouterr().out

    assert main(["bluetooth", "untrust", address, "--root", str(root)]) == 0
    assert "untrusted" in capsys.readouterr().out
    assert calls == [(address, True), (address, False)]


def test_state_command_prints_and_prepares_paths(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["state", "--root", str(root)]) == 0
    assert "Runtime write paths:" in capsys.readouterr().out

    assert main(["state", "--prepare", "--root", str(root)]) == 0
    capsys.readouterr()
    assert (root / "state" / "bluetooth").is_dir()
    assert (root / "state" / "loot").is_dir()


def test_update_command_dry_run_and_failure(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    calls = []

    class FakeManager:
        def __init__(self, root_arg):
            assert Path(root_arg) == root

        def update(self, *, dry_run, module):
            calls.append((dry_run, module))
            return UpdateResult(
                steps=[],
                failures=[] if dry_run else ["module failed"],
                dry_run=dry_run,
            )

    monkeypatch.setattr("platypus.cli.DependencyManager", FakeManager)

    assert main(["update", "--dry-run", "--root", str(root)]) == 0
    assert "Update plan" in capsys.readouterr().out

    assert main(["update", "--root", str(root)]) == 1
    assert "module failed" in capsys.readouterr().out
    assert calls == [(True, None), (False, None)]


def test_update_status_command(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    class FakeManager:
        def __init__(self, root_arg):
            assert Path(root_arg) == root

        def status(self):
            return "External modules:\n  placeholder disabled"

    monkeypatch.setattr("platypus.cli.DependencyManager", FakeManager)

    assert main(["update", "--status", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "External modules:" in output
    assert "placeholder disabled" in output


def test_wifi_commands(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    calls = []

    class FakeManager:
        def __init__(self, wifi_config):
            self.config = wifi_config
            self.config.psk = "stored-passphrase"

        def status(self):
            calls.append("status")
            return type(
                "Status",
                (),
                {
                    "ssid": "Platypus-AP-TEST",
                    "render": lambda self: "Wi-Fi AP: Platypus-AP-TEST\n  PSK: stored-passphrase",
                },
            )()

        def ensure_psk(self, *, regenerate=False):
            calls.append(("psk", regenerate))
            return "stored-passphrase"

        def set_psk(self, psk):
            calls.append(("set", psk))
            return psk

        def start(self):
            calls.append("start")
            return self.status()

        def stop(self):
            calls.append("stop")

    monkeypatch.setattr("platypus.cli.WifiManager", FakeManager)

    assert main(["wifi", "status", "--root", str(root)]) == 0
    assert "Platypus-AP-TEST" in capsys.readouterr().out

    assert main(["wifi", "psk", "--root", str(root)]) == 0
    assert capsys.readouterr().out.strip() == "stored-passphrase"

    assert main(["wifi", "configure", "--psk", "new-passphrase", "--root", str(root)]) == 0
    assert "new-passphrase" in capsys.readouterr().out

    assert main(["wifi", "start", "--root", str(root)]) == 0
    assert "Wi-Fi AP started" in capsys.readouterr().out

    assert main(["wifi", "stop", "--root", str(root)]) == 0
    assert "Wi-Fi AP stopped" in capsys.readouterr().out

    assert calls == [
        "status",
        ("psk", False),
        ("set", "new-passphrase"),
        "status",
        "start",
        "status",
        "stop",
    ]


def test_payload_requirements_reports_header_and_missing_hardware(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    (root / "payloads" / "ducky").mkdir(parents=True, exist_ok=True)
    (root / "payloads" / "ducky" / "typing.txt").write_text(
        "REM requires: hid\nSTRING hi\n", encoding="utf-8"
    )

    assert main(["payload", "requirements", "payloads/ducky/typing.txt", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "declared in file: hid" in output
    assert "missing" in output and "hid" in output


def test_payload_run_refuses_when_a_requirement_is_missing(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    (root / "payloads" / "ducky").mkdir(parents=True, exist_ok=True)
    (root / "payloads" / "ducky" / "typing.txt").write_text(
        "REM requires: hid\nSTRING hi\n", encoding="utf-8"
    )

    assert main(["payload", "run", "payloads/ducky/typing.txt", "--root", str(root)]) == 1
    assert "missing requirement(s) hid" in capsys.readouterr().out


def test_capabilities_lists_every_known_capability(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["capabilities", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    for name in ("usb-gadget", "hid", "storage", "usb-net", "network", "bluetooth", "wifi"):
        assert name in output


def test_boot_stage_flags_are_accepted(monkeypatch, tmp_path: Path, capsys):
    root = make_install_root(tmp_path)
    monkeypatch.setattr(
        "platypus.cli.Orchestrator",
        lambda install_root, **kwargs: Orchestrator(
            install_root,
            fs=MemoryFS(udcs=["ci-udc"]),
            udc="ci-udc",
            **kwargs,
        ),
    )

    assert main(["boot", "--stage", "gadget", "--root", str(root)]) == 0
    assert "Mode: stealth" in capsys.readouterr().out
    assert main(["boot", "--stage", "payloads", "--root", str(root)]) == 0
    assert "Mode:" in capsys.readouterr().out
