from platypus.cli import main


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
