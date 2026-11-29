from pathlib import Path

from platypus.cli import main

REPO_MODES = Path(__file__).resolve().parents[1] / "modes"


def make_install_root(tmp_path: Path) -> Path:
    root = tmp_path / "install"
    (root / "modes").mkdir(parents=True)
    (root / "state").mkdir()
    (root / "state" / "arming.img").write_bytes(b"\0" * 16)
    for relative in ("arming.yaml", "examples/hid_ecm.yaml", "examples/attack.yaml"):
        source = REPO_MODES / relative
        target = root / "modes" / relative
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


def test_mode_list_active_and_set(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["mode", "list", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "arming" in output
    assert "hid_ecm" in output
    assert "Active: (not set)" in output

    assert main(["mode", "set", "arming", "--root", str(root)]) == 0
    capsys.readouterr()

    assert main(["mode", "active", "--root", str(root)]) == 0
    assert capsys.readouterr().out.strip() == "arming"

    assert main(["mode", "list", "--root", str(root)]) == 0
    assert "arming" in capsys.readouterr().out


def test_mode_show_parses_metadata(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["mode", "show", "attack", "--root", str(root)]) == 0
    output = capsys.readouterr().out
    assert "Name        : attack" in output
    assert "USB         : hid, ecm" in output
    assert "Payloads    : 1" in output


def test_boot_without_active_mode_reports_error(tmp_path: Path, capsys):
    root = make_install_root(tmp_path)

    assert main(["boot", "--root", str(root)]) == 1
    assert "no active mode" in capsys.readouterr().err
