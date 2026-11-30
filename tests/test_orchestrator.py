import itertools
from pathlib import Path
from typing import Optional

import pytest

from platypus.gadget.configfs import MemoryFS
from platypus.modes import (
    DEFAULT_MODE_NAME,
    ModeNotFound,
    read_staged_mode,
    write_staged_mode,
)
from platypus.orchestrator import Orchestrator, read_current_mode
from platypus.payloads import PayloadResult
from platypus.requirements import CapabilityState
from platypus.staging import read_staged_payload, write_staged_payload

REPO_MODES = Path(__file__).resolve().parents[1] / "modes"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    install_root = tmp_path / "install"
    (install_root / "modes").mkdir(parents=True)
    (install_root / "state").mkdir()
    (install_root / "state" / "arming.img").write_bytes(b"\0" * 16)
    for relative in (
        "stealth.yaml",
        "arming.yaml",
        "examples/hid_ecm.yaml",
        "examples/attack.yaml",
    ):
        source = REPO_MODES / relative
        target = install_root / "modes" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return install_root


def make_orchestrator(
    root: Path, fs: Optional[MemoryFS] = None, **kwargs
) -> Orchestrator:
    kwargs.setdefault("run_payloads", False)
    return Orchestrator(root, fs=fs or MemoryFS(udcs=["ci-udc"]), udc="ci-udc", **kwargs)


class FakeRunner:
    def __init__(self, results):
        self.results = results
        self.seen = []

    def run_one(self, payload):
        self.seen.append(payload)
        return self.results[len(self.seen) - 1]


def test_set_staged_mode_validates_before_writing(root: Path):
    orchestrator = make_orchestrator(root)

    with pytest.raises(ModeNotFound):
        orchestrator.set_staged_mode("typo")
    assert read_staged_mode(root / "modes") is None

    path = orchestrator.set_staged_mode("arming")
    assert path == root / "modes" / "staged"
    assert orchestrator.get_staged_mode_name() == "arming"


def test_apply_mode_builds_gadget_without_changing_staged_pointer(root: Path):
    fs = MemoryFS(udcs=["ci-udc"])
    result = make_orchestrator(root, fs).apply_mode("arming")

    assert result.mode == "arming"
    assert result.gadget is not None
    assert result.gadget.active is True
    assert result.gadget.gadget == "platypus"
    assert result.gadget.functions == ["mass_storage.usb0"]
    assert fs.is_symlink("platypus/configs/c.1/mass_storage.usb0")
    assert read_staged_mode(root / "modes") is None
    assert read_current_mode(root) == "arming"
    assert (root / "state" / "current_mode").read_text().strip() == "arming"


def test_apply_stealth_mode_detaches_usb_gadget(root: Path):
    fs = MemoryFS(udcs=["ci-udc"])
    orchestrator = make_orchestrator(root, fs)
    orchestrator.apply_mode("arming")
    assert fs.exists("platypus")

    result = orchestrator.apply_mode(DEFAULT_MODE_NAME)

    assert result.mode == DEFAULT_MODE_NAME
    assert result.gadget is not None
    assert result.gadget.active is False
    assert result.gadget.functions == []
    assert not fs.exists("platypus")
    assert read_current_mode(root) == DEFAULT_MODE_NAME


def test_run_applies_staged_mode_and_persists_it(root: Path):
    write_staged_mode(root / "modes", "attack")
    fs = MemoryFS(udcs=["ci-udc"])

    result = make_orchestrator(root, fs).run()

    assert result.mode == "attack"
    assert result.gadget is not None
    assert sorted(result.gadget.functions) == ["ecm.usb0", "hid.usb0"]
    assert len(result.payloads) == 1
    assert result.actions == []
    assert read_staged_mode(root / "modes") == "attack"
    assert read_current_mode(root) == "attack"


def test_run_without_staged_mode_uses_stealth_default(root: Path):
    result = make_orchestrator(root).run()

    assert result.mode == DEFAULT_MODE_NAME
    assert result.gadget is not None
    assert result.gadget.active is False
    assert read_current_mode(root) == DEFAULT_MODE_NAME


def test_run_without_staged_mode_or_stealth_fails(tmp_path: Path):
    root = tmp_path / "install"
    (root / "modes").mkdir(parents=True)
    (root / "state").mkdir()

    with pytest.raises(ModeNotFound, match="no staged mode"):
        make_orchestrator(root).run()


def test_invalid_switch_to_target_does_not_change_staged_mode(root: Path):
    mode_file = root / "modes" / "bad_switch.yaml"
    mode_file.write_text(
        "name: bad_switch\n"
        "usb:\n"
        "  functions: [hid]\n"
        "on_finish: switch_to missing_mode\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "bad_switch")

    result = make_orchestrator(root).run()

    assert result.actions and result.actions[0].startswith("invalid switch_to target")
    assert read_staged_mode(root / "modes") == "bad_switch"


def test_switch_to_updates_staged_mode(root: Path):
    mode_file = root / "modes" / "switcher.yaml"
    mode_file.write_text(
        "name: switcher\n"
        "usb:\n"
        "  functions: [hid]\n"
        "on_finish: switch_to arming\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "switcher")

    result = make_orchestrator(root).run()

    assert result.actions == ["switched staged mode to arming"]
    assert read_staged_mode(root / "modes") == "arming"


def test_run_executes_payloads_and_reports_failures(root: Path):
    mode_file = root / "modes" / "with_payloads.yaml"
    mode_file.write_text(
        "name: with_payloads\n"
        "usb:\n"
        "  functions: [hid]\n"
        "payload:\n"
        "  - payloads/python/hello.py\n"
        "  - payloads/python/broken.py\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "with_payloads")
    runner = FakeRunner(
        [
            PayloadResult("python", "hello.py", True, output="ok"),
            PayloadResult("python", "broken.py", False, error="boom"),
        ]
    )

    result = make_orchestrator(root, runner=runner, run_payloads=True).run()

    assert len(runner.seen) == 2
    assert len(result.results) == 2
    assert result.has_failures is True
    assert "FAILED" in result.render()
    assert "boom" in result.render()


def test_run_can_skip_payloads(root: Path):
    mode_file = root / "modes" / "with_payloads.yaml"
    mode_file.write_text(
        "name: with_payloads\nusb:\n  functions: [hid]\npayload: [payloads/python/hello.py]\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "with_payloads")
    runner = FakeRunner([])

    result = make_orchestrator(root, runner=runner, run_payloads=False).run()

    assert runner.seen == []
    assert result.results == []
    assert result.has_failures is False
    assert "defined (not run)" in result.render()


def test_on_finish_reboot_is_recorded_but_not_executed(root: Path, tmp_path: Path):
    mode_file = root / "modes" / "rebooting.yaml"
    mode_file.write_text(
        "name: rebooting\n"
        "usb:\n"
        "  functions: [hid]\n"
        "on_finish: reboot\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "rebooting")

    result = make_orchestrator(root).run()

    assert result.actions == ["reboot requested (not executed automatically)"]
    assert read_staged_mode(root / "modes") == "rebooting"


def test_run_appends_and_clears_successful_staged_payload(root: Path):
    (root / "payloads" / "ducky").mkdir(parents=True)
    (root / "payloads" / "ducky" / "rickroll.txt").write_text(
        "REM demo\n", encoding="utf-8"
    )
    mode_file = root / "modes" / "hid_only_local.yaml"
    mode_file.write_text(
        "name: hid_only_local\nusb:\n  functions: [hid]\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "hid_only_local")
    staged = "payloads/ducky/rickroll.txt"
    write_staged_payload(root, staged)
    runner = FakeRunner([PayloadResult("ducky", staged, True)])

    result = make_orchestrator(root, runner=runner, run_payloads=True).run()

    assert runner.seen[-1] == {"file": staged}
    assert result.payloads[-1] == {"file": staged}
    assert read_staged_payload(root) is None


def test_run_keeps_staged_payload_when_it_fails(root: Path):
    (root / "payloads" / "ducky").mkdir(parents=True)
    (root / "payloads" / "ducky" / "rickroll.txt").write_text(
        "REM demo\n", encoding="utf-8"
    )
    mode_file = root / "modes" / "hid_only_local.yaml"
    mode_file.write_text(
        "name: hid_only_local\nusb:\n  functions: [hid]\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "hid_only_local")
    staged = "payloads/ducky/rickroll.txt"
    write_staged_payload(root, staged)
    runner = FakeRunner([PayloadResult("ducky", staged, False, error="no HID")])

    result = make_orchestrator(root, runner=runner, run_payloads=True).run()

    assert result.has_failures is True
    assert read_staged_payload(root) == staged


def test_run_without_payloads_does_not_clear_staged_payload(root: Path):
    mode_file = root / "modes" / "hid_only_local.yaml"
    mode_file.write_text(
        "name: hid_only_local\nusb:\n  functions: [hid]\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "hid_only_local")
    staged = "payloads/ducky/rickroll.txt"
    write_staged_payload(root, staged)

    result = make_orchestrator(root, run_payloads=False).run()

    assert result.payloads == [{"file": staged}]
    assert read_staged_payload(root) == staged


class FakeProbe:
    """Stands in for the hardware: only the named capabilities are ready."""

    def __init__(self, ready=()):
        self.ready = set(ready)

    def check(self, name):
        return CapabilityState(name, name in self.ready, "fake")

    def check_all(self, names):
        return [self.check(name) for name in names]


def write_hid_mode(root: Path, name: str, payload_lines: str = "") -> None:
    (root / "modes" / f"{name}.yaml").write_text(
        f"name: {name}\nusb:\n  functions: [hid]\n{payload_lines}",
        encoding="utf-8",
    )


def test_gadget_stage_applies_gadget_but_not_payloads_or_on_finish(root: Path):
    (root / "modes" / "switcher.yaml").write_text(
        "name: switcher\nusb:\n  functions: [hid]\n"
        "payload: [payloads/python/hello.py]\non_finish: switch_to arming\n",
        encoding="utf-8",
    )
    write_staged_mode(root / "modes", "switcher")
    runner = FakeRunner([])

    result = make_orchestrator(root, runner=runner, run_payloads=True).run("gadget")

    assert result.gadget is not None and result.gadget.active is True
    assert runner.seen == []
    assert result.actions == []
    assert read_staged_mode(root / "modes") == "switcher"
    assert read_current_mode(root) == "switcher"


def test_payloads_stage_runs_current_mode_not_staged(root: Path):
    write_hid_mode(root, "current_one", "payload: [payloads/python/hello.py]\n")
    write_hid_mode(root, "staged_two")
    write_staged_mode(root / "modes", "staged_two")
    (root / "state" / "current_mode").write_text("current_one\n", encoding="utf-8")
    runner = FakeRunner([PayloadResult("python", "payloads/python/hello.py", True)])

    result = make_orchestrator(root, runner=runner, run_payloads=True).run("payloads")

    assert result.mode == "current_one"
    assert runner.seen == [{"file": "payloads/python/hello.py", "requires": []}]
    assert result.gadget is not None
    assert read_staged_mode(root / "modes") == "staged_two"


def test_payload_with_missing_requirement_is_blocked_and_keeps_staged_payload(root: Path):
    (root / "payloads" / "ducky").mkdir(parents=True)
    (root / "payloads" / "ducky" / "rickroll.txt").write_text(
        "REM requires: hid\nSTRING hi\n", encoding="utf-8"
    )
    write_hid_mode(root, "no_hid_needed")
    write_staged_mode(root / "modes", "no_hid_needed")
    staged = "payloads/ducky/rickroll.txt"
    write_staged_payload(root, staged)
    runner = FakeRunner([])

    result = make_orchestrator(
        root,
        runner=runner,
        run_payloads=True,
        probe=FakeProbe(),
        sleep=lambda _: None,
        clock=itertools.count(0, 40).__next__,
    ).run()

    assert runner.seen == []
    assert result.has_failures is True
    assert "missing requirement(s) hid" in result.results[-1].error
    assert read_staged_payload(root) == staged


def test_payload_runs_once_its_requirements_are_ready(root: Path):
    write_hid_mode(
        root,
        "needs_net",
        "payload:\n  - file: payloads/python/hello.py\n    requires: [network]\n"
        "    requires_timeout: 0\n",
    )
    write_staged_mode(root / "modes", "needs_net")
    runner = FakeRunner([PayloadResult("python", "payloads/python/hello.py", True)])

    result = make_orchestrator(
        root, runner=runner, run_payloads=True, probe=FakeProbe({"network"})
    ).run()

    assert result.has_failures is False
    assert len(runner.seen) == 1


def test_payloads_without_requirements_never_probe_hardware(root: Path):
    write_hid_mode(root, "plain", "payload: [payloads/python/hello.py]\n")
    write_staged_mode(root / "modes", "plain")

    class ExplodingProbe:
        def check_all(self, names):
            raise AssertionError("no probe expected")

    runner = FakeRunner([PayloadResult("python", "payloads/python/hello.py", True)])
    result = make_orchestrator(
        root, runner=runner, run_payloads=True, probe=ExplodingProbe()
    ).run()

    assert result.has_failures is False
