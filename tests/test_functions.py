from pathlib import Path

import pytest

from platypus.gadget.configfs import MemoryFS
from platypus.gadget.errors import InvalidFunction, MassStorageBackingMissing
from platypus.gadget.functions import (
    BOOT_KEYBOARD_REPORT_DESCRIPTOR,
    FunctionRequest,
    create_function,
    get_definition,
    is_network_function,
    normalize_name,
    validate_request,
)


def test_aliases_normalize_to_canonical_names():
    assert normalize_name("Keyboard") == "hid"
    assert normalize_name("mass-storage") == "mass_storage"
    assert normalize_name("serial") == "acm"
    assert normalize_name("unknown") == "unknown"


def test_get_definition_rejects_unknown_function():
    with pytest.raises(InvalidFunction):
        get_definition("toaster")


def test_network_function_detection():
    assert is_network_function("ecm")
    assert is_network_function("rndis")
    assert not is_network_function("hid")


def test_hid_descriptor_is_a_boot_keyboard_descriptor():
    descriptor = BOOT_KEYBOARD_REPORT_DESCRIPTOR
    assert len(descriptor) == 63
    assert descriptor[0:2] == bytes([0x05, 0x01])
    assert descriptor[-1] == 0xC0
    assert bytes([0x19, 0xE0, 0x29, 0xE7]) in descriptor  # modifier usages
    assert bytes([0x81, 0x02]) in descriptor  # modifier bits are Data/Var


def test_validate_request_resolves_mass_storage_backing_file(tmp_path: Path):
    (tmp_path / "disk.img").write_bytes(b"\0" * 16)
    request = FunctionRequest("storage", {"file": "disk.img"})

    validated = validate_request(request, tmp_path)

    assert validated.name == "mass_storage"
    assert validated.options["backing_file"] == str(tmp_path / "disk.img")


def test_validate_request_rejects_missing_backing_file(tmp_path: Path):
    request = FunctionRequest("mass_storage", {"file": "missing.img"})
    with pytest.raises(MassStorageBackingMissing):
        validate_request(request, tmp_path)


def test_create_function_mass_storage_tolerates_preexisting_lun(tmp_path: Path):
    """configfs auto-creates lun.0 when mass_storage.usb0 is created."""
    (tmp_path / "disk.img").write_bytes(b"\0" * 16)
    fs = MemoryFS()
    fs.mkdir("platypus/functions/mass_storage.usb0/lun.0", parents=True)
    request = FunctionRequest("mass_storage", {"file": "disk.img"})

    name = create_function(fs, "platypus", request, tmp_path)

    assert name == "mass_storage.usb0"
    assert fs.read_text("platypus/functions/mass_storage.usb0/lun.0/file") == str(
        tmp_path / "disk.img"
    )


def test_create_function_writes_hid_attributes():
    fs = MemoryFS()
    name = create_function(fs, "platypus", FunctionRequest("hid"), Path("/opt/platypus"))

    assert name == "hid.usb0"
    assert fs.read_bytes("platypus/functions/hid.usb0/report_desc") == BOOT_KEYBOARD_REPORT_DESCRIPTOR
    assert fs.read_text("platypus/functions/hid.usb0/report_length") == "8"
    assert fs.read_text("platypus/functions/hid.usb0/protocol") == "1"
    assert fs.read_text("platypus/functions/hid.usb0/subclass") == "1"


def test_create_function_writes_rndis_attributes():
    fs = MemoryFS()
    create_function(fs, "platypus", FunctionRequest("rndis"), Path("/opt/platypus"))

    assert fs.read_text("platypus/functions/rndis.usb0/qw_sign") == "MSFT100"
    assert fs.read_text("platypus/functions/rndis.usb0/b_vendor_code") == "0xCD"
    assert fs.read_text("platypus/functions/rndis.usb0/ifname") == "usb%d"


def test_create_function_rndis_modern_os_desc_layout():
    """Kernels 5.12+ keep OS descriptors at gadget/interface level."""
    fs = MemoryFS()
    fs.mkdir("platypus/os_desc", parents=True)
    fs.mkdir("platypus/functions/rndis.usb0/os_desc/interface.rndis", parents=True)

    create_function(fs, "platypus", FunctionRequest("rndis"), Path("/opt/platypus"))

    assert fs.read_text("platypus/os_desc/qw_sign") == "MSFT100"
    assert fs.read_text("platypus/os_desc/b_vendor_code") == "0xCD"
    assert fs.read_text("platypus/os_desc/use") == "1"
    iface = "platypus/functions/rndis.usb0/os_desc/interface.rndis"
    assert fs.read_text(f"{iface}/compatible_id") == "RNDIS"
    assert fs.read_text(f"{iface}/sub_compatible_id") == "5162001"


def test_network_ifname_is_a_kernel_compatible_pattern():
    """Modern kernels reject exact names; ifname must contain '%d'."""
    fs = MemoryFS()
    create_function(fs, "platypus", FunctionRequest("ecm"), Path("/opt/platypus"))
    assert fs.read_text("platypus/functions/ecm.usb0/ifname") == "usb%d"

    fs = MemoryFS()
    create_function(
        fs,
        "platypus",
        FunctionRequest("ecm", {"ifname": "usb0"}),
        Path("/opt/platypus"),
    )
    assert fs.read_text("platypus/functions/ecm.usb0/ifname") == "usb%d"
