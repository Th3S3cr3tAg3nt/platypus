from pathlib import Path

from platypus.gadget.manager import GadgetStatus
from platypus.payloads.context import PayloadContext, parse_ip_addr_output, safe_name


def test_safe_name_sanitizes_mode_names():
    assert safe_name("Attack Mode/../x") == "Attack_Mode_x"
    assert safe_name("---") == "manual"


def test_context_environment_and_loot_helpers(tmp_path: Path):
    status = GadgetStatus(
        active=True, gadget="platypus", udc="ci-udc", functions=["hid.usb0"]
    )
    context = PayloadContext(tmp_path, mode_name="demo", gadget=status)

    env = context.environment()
    assert env["PLATYPUS_ROOT"] == str(tmp_path)
    assert env["PLATYPUS_MODE"] == "demo"
    assert env["PLATYPUS_UDC"] == "ci-udc"
    assert env["PLATYPUS_USB_FUNCTIONS"] == "hid.usb0"
    assert env["PLATYPUS_LOOT_DIR"] == str(tmp_path / "state" / "loot" / "demo")

    first = context.write_loot("capture.txt", "hello")
    second = context.write_loot("raw.bin", b"\x00\x01")
    assert first.read_text() == "hello"
    assert second.read_bytes() == b"\x00\x01"
    assert context.list_loot() == sorted([first, second])

    # Path traversal in the loot name must not escape the loot directory.
    escaped = context.write_loot("../../evil.txt", "no")
    assert escaped.parent == first.parent


def test_led_and_mode_switch_helpers(tmp_path: Path):
    context = PayloadContext(tmp_path, mode_name="demo")
    (tmp_path / "modes").mkdir()
    (tmp_path / "modes" / "arming.yaml").write_text("name: arming\n", encoding="utf-8")

    led_path = context.set_led("blink_amber")
    active_path = context.switch_mode("arming")

    assert led_path.read_text().strip() == "blink_amber"
    assert active_path.read_text().strip() == "arming"


def test_parse_ip_addr_output():
    sample = (
        "1: lo    inet 127.0.0.1/8 scope host lo\n"
        "2: usb0  inet 10.0.0.2/24 brd 10.0.0.255 scope global usb0\n"
        "2: usb0  inet6 fe80::1/64 scope link\n"
    )
    info = parse_ip_addr_output(sample)
    assert info["lo"]["ipv4"] == ["127.0.0.1"]
    assert info["usb0"]["ipv4"] == ["10.0.0.2"]
    assert info["usb0"]["ipv6"] == ["fe80::1"]


def test_wait_for_ip_uses_network_function_and_sleep(monkeypatch, tmp_path: Path):
    sleeps = []
    context = PayloadContext(
        tmp_path,
        sleep_fn=sleeps.append,
        network_fn=lambda: {"usb0": {"ipv4": ["10.0.0.2"]}},
    )
    assert context.wait_for_ip("usb0", timeout=0) is True
    assert sleeps == []

    context.network_fn = lambda: {"usb0": {"ipv4": []}}
    assert context.wait_for_ip("usb0", timeout=0) is False
