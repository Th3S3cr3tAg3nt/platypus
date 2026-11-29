import errno
import os
from pathlib import Path

import pytest

from platypus.gadget.configfs import ConfigFS, MemoryFS


def test_memory_fs_records_operations():
    fs = MemoryFS(udcs=["ci-udc"])
    fs.mkdir("platypus/functions/hid.usb0", parents=True)
    fs.mkdir("platypus/configs/c.1", parents=True)
    fs.write_text("platypus/idVendor", "0x1d6b")
    fs.symlink("functions/hid.usb0", "platypus/configs/c.1/hid.usb0")

    kinds = [operation.kind for operation in fs.operations]
    assert "mkdir" in kinds
    assert kinds[-2:] == ["write_text", "symlink"]
    assert fs.is_dir("/platypus/functions/hid.usb0")
    assert fs.is_symlink("platypus/configs/c.1/hid.usb0")
    assert fs.list_udcs() == ["ci-udc"]


def test_memory_fs_rmdir_rejects_non_empty_directory():
    fs = MemoryFS()
    fs.mkdir("platypus")
    fs.write_text("platypus/idVendor", "0x1d6b")

    with pytest.raises(OSError):
        fs.rmdir("platypus")


def test_memory_fs_rmtree_removes_everything():
    fs = MemoryFS()
    fs.mkdir("platypus/functions/hid.usb0", parents=True)
    fs.write_text("platypus/functions/hid.usb0/report_length", "8")
    fs.mkdir("platypus/configs/c.1", parents=True)
    fs.symlink("functions/hid.usb0", "platypus/configs/c.1/hid.usb0")

    fs.rmtree("platypus")

    assert not fs.exists("platypus")
    assert fs.operations[-1].kind == "rmdir"


def test_memory_fs_simulated_write_failures():
    fs = MemoryFS(fail_writes={"platypus/UDC": 2})
    fs.mkdir("platypus")
    with pytest.raises(OSError):
        fs.write_text("platypus/UDC", "ci-udc")
    with pytest.raises(OSError):
        fs.write_text("platypus/UDC", "ci-udc")
    fs.write_text("platypus/UDC", "ci-udc")
    assert fs.read_text("platypus/UDC") == "ci-udc"


def test_configfs_prefixes_root(tmp_path: Path):
    fs = ConfigFS(root=tmp_path, udc_root=tmp_path / "udc")
    fs.mkdir("platypus")
    fs.write_text("platypus/idVendor", "0x1d6b")

    assert (tmp_path / "platypus" / "idVendor").read_text() == "0x1d6b"
    assert fs.read_text("platypus/idVendor") == "0x1d6b"


def test_configfs_rmtree_tolerates_eperm_on_fixed_groups(tmp_path: Path, monkeypatch):
    """configfs fixed groups reject rmdir but vanish with their parent."""
    fs = ConfigFS(root=tmp_path, udc_root=tmp_path / "udc")
    fs.mkdir("platypus/functions", parents=True)
    original_rmdir = Path.rmdir

    def fake_rmdir(self):
        if self.name == "functions":
            raise OSError(errno.EPERM, "Operation not permitted", str(self))
        if self.name == "platypus":
            # Real configfs drops fixed groups with the parent gadget.
            os.rmdir(self / "functions")
        return original_rmdir(self)

    monkeypatch.setattr(Path, "rmdir", fake_rmdir)

    fs.rmtree("platypus")  # must not raise
    assert not (tmp_path / "platypus").exists()


def test_configfs_symlink_target_is_absolute_and_resolves(tmp_path: Path):
    """A root-relative target must become absolute or Linux resolves it
    against the link's own directory (configs/c.1), where it does not exist.
    """
    fs = ConfigFS(root=tmp_path, udc_root=tmp_path / "udc")
    fs.mkdir("platypus/functions/hid.usb0", parents=True)
    fs.mkdir("platypus/configs/c.1", parents=True)

    fs.symlink("platypus/functions/hid.usb0", "platypus/configs/c.1/hid.usb0")

    link = tmp_path / "platypus" / "configs" / "c.1" / "hid.usb0"
    assert link.is_symlink()
    assert Path(link.readlink()).is_absolute()
    assert link.resolve() == tmp_path / "platypus" / "functions" / "hid.usb0"
    assert link.exists()
