from pathlib import Path

import pytest

from platypus.gadget.configfs import ConfigFS, MemoryFS
from platypus.gadget.errors import BindFailed, InvalidSpec, MassStorageBackingMissing, NoUDCFound
from platypus.gadget.functions import FunctionRequest
from platypus.gadget.manager import GadgetManager, GadgetSpec


def make_manager(fs: MemoryFS, **kwargs) -> GadgetManager:
    return GadgetManager(
        fs=fs,
        udc="ci-udc",
        retries=kwargs.pop("retries", 3),
        retry_delay=0,
        sleep_fn=lambda _seconds: None,
        **kwargs,
    )


def test_apply_builds_expected_tree():
    fs = MemoryFS(udcs=["ci-udc"])
    spec = GadgetSpec(functions=[FunctionRequest("hid")])

    status = make_manager(fs).apply(spec)

    assert status.active is True
    assert status.udc == "ci-udc"
    assert status.functions == ["hid.usb0"]
    assert fs.read_text("platypus/idVendor") == "0x1d6b"
    assert fs.read_text("platypus/idProduct") == "0x0104"
    assert fs.read_text("platypus/strings/0x409/manufacturer") == "Platypus"
    assert fs.is_symlink("platypus/configs/c.1/hid.usb0")


def test_apply_with_real_configfs_creates_resolvable_links(tmp_path: Path):
    """Regression: symlinks must point at real function directories when the
    real filesystem adapter is used, not just in the in-memory dry run.
    """
    root = tmp_path / "config"
    root.mkdir()
    udc_root = tmp_path / "udc"
    udc_root.mkdir()
    (udc_root / "ci-udc").mkdir()
    fs = ConfigFS(root=root, udc_root=udc_root)
    manager = GadgetManager(
        fs=fs, udc="ci-udc", retries=1, sleep_fn=lambda _seconds: None
    )

    status = manager.apply(GadgetSpec(functions=[FunctionRequest("hid")]))

    assert status.active is True
    link = root / "platypus" / "configs" / "c.1" / "hid.usb0"
    assert link.is_symlink()
    assert link.exists()
    assert link.resolve() == root / "platypus" / "functions" / "hid.usb0"


def test_apply_is_idempotent():
    fs = MemoryFS(udcs=["ci-udc"])
    manager = make_manager(fs)
    spec = GadgetSpec(functions=[FunctionRequest("hid")])

    manager.apply(spec)
    first_links = dict(fs.links)
    manager.apply(spec)

    assert dict(fs.links) == first_links
    assert fs.read_text("platypus/UDC") == "ci-udc"


def test_teardown_unlinks_config_symlinks_before_rmtree():
    """configfs rejects rmdir of a function still linked from configs/c.1."""
    inner = MemoryFS(udcs=["ci-udc"])
    calls = []

    class RecordingFS:
        def __getattr__(self, name):
            def call(*args, **kwargs):
                calls.append((name, args))
                return getattr(inner, name)(*args, **kwargs)

            return call

    manager = GadgetManager(
        fs=RecordingFS(),
        udc="ci-udc",
        retries=1,
        sleep_fn=lambda _seconds: None,
    )
    manager.apply(GadgetSpec(functions=[FunctionRequest("hid")]))
    calls.clear()

    manager.teardown()

    link_call = ("unlink", ("platypus/configs/c.1/hid.usb0",))
    tree_call = ("rmtree", ("platypus",))
    assert link_call in calls
    assert tree_call in calls
    assert calls.index(link_call) < calls.index(tree_call)


def test_teardown_removes_gadget_completely():
    fs = MemoryFS(udcs=["ci-udc"])
    manager = make_manager(fs)
    manager.apply(GadgetSpec(functions=[FunctionRequest("hid")]))

    manager.teardown()

    assert not fs.exists("platypus")


def test_apply_rejects_no_functions():
    fs = MemoryFS(udcs=["ci-udc"])
    with pytest.raises(InvalidSpec):
        make_manager(fs).apply(GadgetSpec())


def test_apply_rejects_ecm_and_rndis_together():
    fs = MemoryFS(udcs=["ci-udc"])
    spec = GadgetSpec(functions=[FunctionRequest("ecm"), FunctionRequest("rndis")])
    with pytest.raises(InvalidSpec):
        make_manager(fs).apply(spec)

    spec.allow_multiple_network = True
    status = make_manager(fs).apply(spec)
    assert status.functions == ["ecm.usb0", "rndis.usb0"]


def test_apply_rejects_duplicate_functions():
    fs = MemoryFS(udcs=["ci-udc"])
    spec = GadgetSpec(functions=[FunctionRequest("hid"), FunctionRequest("keyboard")])
    with pytest.raises(InvalidSpec):
        make_manager(fs).apply(spec)


def test_apply_rejects_missing_mass_storage_file(tmp_path: Path):
    fs = MemoryFS(udcs=["ci-udc"])
    spec = GadgetSpec(
        functions=[FunctionRequest("mass_storage", {"file": "missing.img"})],
        install_root=tmp_path,
    )
    with pytest.raises(MassStorageBackingMissing):
        make_manager(fs).apply(spec)


def test_no_udc_raises():
    fs = MemoryFS()
    manager = GadgetManager(fs=fs, retry_delay=0, sleep_fn=lambda _: None)
    with pytest.raises(NoUDCFound):
        manager.apply(GadgetSpec(functions=[FunctionRequest("hid")]))


def test_udc_bind_retries_then_succeeds():
    fs = MemoryFS(udcs=["ci-udc"], fail_writes={"platypus/UDC": 2})
    manager = make_manager(fs, retries=3)

    status = manager.apply(GadgetSpec(functions=[FunctionRequest("hid")]))

    assert status.active is True


def test_udc_bind_exhausts_retries():
    fs = MemoryFS(udcs=["ci-udc"], fail_writes={"platypus/UDC": 5})
    manager = make_manager(fs, retries=2)

    with pytest.raises(BindFailed):
        manager.apply(GadgetSpec(functions=[FunctionRequest("hid")]))
