from pathlib import Path

import pytest

from platypus.gadget import GadgetStatus
from platypus.modes import InvalidMode, load_mode
from platypus.requirements import (
    CapabilityProbe,
    RequirementError,
    describe_missing,
    header_requirements,
    normalize_requirements,
    payload_requirements,
    requires_timeout,
    wait_for_capabilities,
)


def gadget(functions=(), udc="ci-udc", active=True):
    return GadgetStatus(active=active, gadget="platypus", udc=udc, functions=list(functions))


def probe(functions=(), interfaces=None, sys_root=None):
    return CapabilityProbe(
        gadget_status=lambda: gadget(functions),
        interfaces=lambda: interfaces or {},
        sys_root=sys_root or Path("/nonexistent-platypus-root"),
        hid_device="/nonexistent-platypus-hidg0",
    )


def test_normalize_accepts_lists_and_comma_strings_and_dedupes():
    assert normalize_requirements(["HID", "network", "hid"]) == ["hid", "network"]
    assert normalize_requirements("hid, wifi") == ["hid", "wifi"]
    assert normalize_requirements(None) == []


def test_normalize_rejects_unknown_capabilities():
    with pytest.raises(RequirementError, match="unknown capability 'printer'"):
        normalize_requirements(["printer"])


def test_header_requirements_read_ducky_and_script_comments(tmp_path: Path):
    ducky = tmp_path / "a.txt"
    ducky.write_text("REM requires: hid, network\nSTRING hi\n", encoding="utf-8")
    script = tmp_path / "b.py"
    script.write_text("#!/usr/bin/env python3\n# requires: wifi\nprint('x')\n", encoding="utf-8")
    none = tmp_path / "c.sh"
    none.write_text("echo hi\n", encoding="utf-8")

    assert header_requirements(ducky) == ["hid", "network"]
    assert header_requirements(script) == ["wifi"]
    assert header_requirements(none) == []


def test_header_outside_first_lines_is_ignored(tmp_path: Path):
    payload = tmp_path / "late.txt"
    payload.write_text("REM x\n" * 50 + "REM requires: hid\n", encoding="utf-8")

    assert header_requirements(payload) == []


def test_payload_requirements_combines_mode_and_header(tmp_path: Path):
    (tmp_path / "payloads").mkdir()
    (tmp_path / "payloads" / "p.txt").write_text("REM requires: hid\n", encoding="utf-8")

    names = payload_requirements(
        {"file": "payloads/p.txt", "requires": ["network", "hid"]}, tmp_path
    )

    assert names == ["network", "hid"]


def test_requires_timeout_validation():
    assert requires_timeout({}) == 30.0
    assert requires_timeout({"requires_timeout": 5}) == 5.0
    with pytest.raises(RequirementError):
        requires_timeout({"requires_timeout": -1})
    with pytest.raises(RequirementError):
        requires_timeout({"requires_timeout": "soon"})


def test_hid_capability_needs_a_character_device(tmp_path: Path):
    missing = probe().check("hid")
    assert missing.ready is False
    assert "missing" in missing.detail


def test_storage_and_usb_gadget_checks():
    p = probe(functions=["mass_storage.usb0"])
    assert p.check("storage").ready is True
    assert p.check("usb-gadget").ready is True
    assert probe(functions=["hid.usb0"]).check("storage").ready is False

    unbound = CapabilityProbe(
        gadget_status=lambda: gadget(udc="", active=False),
        interfaces=lambda: {},
        sys_root=Path("/nonexistent-platypus-root"),
    )
    assert unbound.check("usb-gadget").ready is False


def test_usb_net_requires_the_gadget_interface_to_exist():
    interfaces = {"usb0": {"ipv4": [], "ipv6": []}}
    assert probe(["ecm.usb0"], interfaces).check("usb-net").ready is True
    assert probe(["ecm.usb1"], interfaces).check("usb-net").ready is False


def test_network_ignores_loopback():
    assert probe(interfaces={"lo": {"ipv4": ["127.0.0.1"]}}).check("network").ready is False
    ready = probe(interfaces={"wlan0": {"ipv4": ["192.168.0.5"]}}).check("network")
    assert ready.ready is True
    assert "192.168.0.5" in ready.detail


def test_probe_errors_are_reported_not_raised():
    def broken():
        raise RuntimeError("configfs gone")

    p = CapabilityProbe(gadget_status=broken, interfaces=lambda: {})
    state = p.check("usb-gadget")
    assert state.ready is False
    assert "configfs gone" in state.detail


def test_wait_for_capabilities_polls_until_ready():
    ticks = iter([0.0, 0.5, 1.0, 1.5, 2.0])
    sleeps = []

    class Probe:
        calls = 0

        def check_all(self, names):
            from platypus.requirements import CapabilityState

            Probe.calls += 1
            return [CapabilityState(name, Probe.calls >= 3, "x") for name in names]

    missing = wait_for_capabilities(
        ["hid"],
        Probe(),
        timeout=10,
        interval=1,
        sleep=sleeps.append,
        clock=lambda: next(ticks),
    )

    assert missing == []
    assert Probe.calls == 3
    assert len(sleeps) == 2


def test_wait_for_capabilities_gives_up_at_the_timeout():
    from platypus.requirements import CapabilityState

    class Probe:
        def check_all(self, names):
            return [CapabilityState(name, False, "absent") for name in names]

    clock_values = iter([0.0, 0.0, 5.0, 11.0])
    missing = wait_for_capabilities(
        ["bluetooth"],
        Probe(),
        timeout=10,
        sleep=lambda _: None,
        clock=lambda: next(clock_values),
    )

    assert [state.name for state in missing] == ["bluetooth"]
    assert "bluetooth" in describe_missing(missing, 10)


def test_mode_loader_rejects_unknown_requirement(tmp_path: Path):
    (tmp_path / "modes").mkdir()
    mode = tmp_path / "modes" / "bad.yaml"
    mode.write_text(
        "name: bad\nusb:\n  functions: [hid]\n"
        "payload:\n  - file: payloads/x.py\n    requires: [printer]\n",
        encoding="utf-8",
    )

    with pytest.raises(InvalidMode, match="unknown capability"):
        load_mode(mode, install_root=tmp_path)
