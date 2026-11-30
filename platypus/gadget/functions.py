"""USB function definitions for configfs composite gadgets."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from ..paths import ENV_ARMING
from .configfs import FsAdapter
from .errors import InvalidFunction, MassStorageBackingMissing


# Standard 63-byte USB boot keyboard report descriptor for /dev/hidg0.
# Byte 0 is the modifier bitmask (LCtrl..RGUI), byte 1 reserved, bytes 2-7
# the 6-key rollover array.  The modifier field must be Data/Var, not Const:
# otherwise the host ignores GUI/CTRL/SHIFT and only plain keys arrive.
BOOT_KEYBOARD_REPORT_DESCRIPTOR = bytes(
    [
        0x05, 0x01,        # USAGE_PAGE (Generic Desktop)
        0x09, 0x06,        # USAGE (Keyboard)
        0xA1, 0x01,        # COLLECTION (Application)
        0x05, 0x07,        #   USAGE_PAGE (Keyboard)
        0x19, 0xE0,        #   USAGE_MINIMUM (Left Control)
        0x29, 0xE7,        #   USAGE_MAXIMUM (Right GUI)
        0x15, 0x00,        #   LOGICAL_MINIMUM (0)
        0x25, 0x01,        #   LOGICAL_MAXIMUM (1)
        0x75, 0x01,        #   REPORT_SIZE (1)
        0x95, 0x08,        #   REPORT_COUNT (8)
        0x81, 0x02,        #   INPUT (Data,Var,Abs) - modifier bits
        0x75, 0x08,        #   REPORT_SIZE (8)
        0x95, 0x01,        #   REPORT_COUNT (1)
        0x81, 0x03,        #   INPUT (Cnst,Var,Abs) - reserved byte
        0x95, 0x05,        #   REPORT_COUNT (5)
        0x75, 0x01,        #   REPORT_SIZE (1)
        0x05, 0x08,        #   USAGE_PAGE (LEDs)
        0x19, 0x01,        #   USAGE_MINIMUM (Num Lock)
        0x29, 0x05,        #   USAGE_MAXIMUM (Kana)
        0x91, 0x02,        #   OUTPUT (Data,Var,Abs)
        0x95, 0x01,        #   REPORT_COUNT (1)
        0x75, 0x03,        #   REPORT_SIZE (3)
        0x91, 0x03,        #   OUTPUT (Cnst,Var,Abs)
        0x95, 0x06,        #   REPORT_COUNT (6)
        0x75, 0x08,        #   REPORT_SIZE (8)
        0x15, 0x00,        #   LOGICAL_MINIMUM (0)
        0x25, 0x65,        #   LOGICAL_MAXIMUM (101)
        0x05, 0x07,        #   USAGE_PAGE (Keyboard)
        0x19, 0x00,        #   USAGE_MINIMUM (Reserved)
        0x29, 0x65,        #   USAGE_MAXIMUM (Keyboard Application)
        0x81, 0x00,        #   INPUT (Data,Ary,Abs)
        0xC0,              # END_COLLECTION
    ]
)


@dataclass
class FunctionRequest:
    """A requested function plus its mode-level options."""

    name: str
    options: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FunctionDefinition:
    """How a logical function maps onto configfs."""

    mode_name: str
    configfs_name: str
    description: str
    aliases: Tuple[str, ...] = ()
    configure: Optional[Callable[[FsAdapter, str, Dict[str, Any]], None]] = None


def _as_bool(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return "1" if str(value).strip().lower() in {"1", "true", "yes", "on"} else "0"


def _configure_hid(fs: FsAdapter, function_dir: str, options: Dict[str, Any]) -> None:
    fs.write_bytes(f"{function_dir}/report_desc", BOOT_KEYBOARD_REPORT_DESCRIPTOR)
    fs.write_text(f"{function_dir}/report_length", str(options.get("report_length", 8)))
    # Advertise the USB boot-interface class so hosts bind it as a keyboard
    # without depending on HID parser quirks.
    fs.write_text(f"{function_dir}/protocol", str(options.get("protocol", 1)))
    fs.write_text(f"{function_dir}/subclass", str(options.get("subclass", 1)))


def _ifname_pattern(value: Any) -> str:
    """Return an interface-name pattern accepted by modern configfs.

    Kernels 5.12+ require u_ether ``ifname`` to contain exactly one ``%d``
    so the net core can pick a free interface name.  Accept the older
    exact-name form (e.g. ``usb0``) for compatibility and convert it.
    """

    name = str(value).strip()
    if "%d" in name:
        return name
    base = name.rstrip("0123456789")
    return (base or "usb") + "%d"


def _configure_ecm(fs: FsAdapter, function_dir: str, options: Dict[str, Any]) -> None:
    fs.write_text(f"{function_dir}/ifname", _ifname_pattern(options.get("ifname", "usb%d")))


def _configure_rndis(fs: FsAdapter, function_dir: str, options: Dict[str, Any]) -> None:
    fs.write_text(f"{function_dir}/ifname", _ifname_pattern(options.get("ifname", "usb%d")))

    qw_sign = str(options.get("qw_sign", "MSFT100"))
    vendor_code = str(options.get("vendor_code", "0xCD"))
    gadget = function_dir.split("/", 1)[0]

    # Kernels 5.12+ moved RNDIS OS descriptors out of the function
    # directory: the signature lives at gadget level and the interface
    # IDs live under os_desc/interface.rndis.  Fall back to the legacy
    # attributes when those directories are absent (older kernels / dry run).
    os_desc = f"{gadget}/os_desc"
    interface_os_desc = f"{function_dir}/os_desc/interface.rndis"
    if fs.is_dir(os_desc) and fs.is_dir(interface_os_desc):
        fs.write_text(f"{os_desc}/qw_sign", qw_sign)
        fs.write_text(f"{os_desc}/b_vendor_code", vendor_code)
        fs.write_text(f"{interface_os_desc}/compatible_id", str(options.get("compatible_id", "RNDIS")))
        fs.write_text(
            f"{interface_os_desc}/sub_compatible_id",
            str(options.get("sub_compatible_id", "5162001")),
        )
        # Enable OS descriptors last, after all fields are populated.
        fs.write_text(f"{os_desc}/use", "1")
    else:
        fs.write_text(f"{function_dir}/qw_sign", qw_sign)
        fs.write_text(f"{function_dir}/b_vendor_code", vendor_code)


def _configure_mass_storage(fs: FsAdapter, function_dir: str, options: Dict[str, Any]) -> None:
    backing_file = options.get("backing_file") or options.get("file")
    if not backing_file:
        raise MassStorageBackingMissing("mass_storage requires a backing file")
    # configfs creates lun.0 automatically with mass_storage.usb0.
    fs.mkdir(f"{function_dir}/lun.0", exist_ok=True)
    fs.write_text(f"{function_dir}/lun.0/file", str(backing_file))
    for key in ("ro", "removable", "cdrom"):
        if key in options:
            fs.write_text(f"{function_dir}/lun.0/{key}", _as_bool(options[key]))


def _configure_acm(_fs: FsAdapter, _function_dir: str, _options: Dict[str, Any]) -> None:
    # acm.usb0 needs no attributes beyond its directory.
    return None


FUNCTIONS: Dict[str, FunctionDefinition] = {
    definition.mode_name: definition
    for definition in (
        FunctionDefinition(
            "hid", "hid.usb0", "Boot keyboard HID (/dev/hidg0)",
            ("keyboard",), _configure_hid,
        ),
        FunctionDefinition(
            "ecm", "ecm.usb0", "Ethernet Control Model networking (usb0)",
            ("ethernet",), _configure_ecm,
        ),
        FunctionDefinition(
            "rndis", "rndis.usb0", "RNDIS networking for Windows hosts",
            (), _configure_rndis,
        ),
        FunctionDefinition(
            "mass_storage", "mass_storage.usb0", "File-backed USB mass storage",
            ("storage",), _configure_mass_storage,
        ),
        FunctionDefinition(
            "acm", "acm.usb0", "Abstract Control Model serial (/dev/ttyGS0)",
            ("serial",), _configure_acm,
        ),
    )
}

ALIASES: Dict[str, str] = {
    alias: definition.mode_name
    for definition in FUNCTIONS.values()
    for alias in definition.aliases
}

NETWORK_FUNCTIONS = frozenset({"ecm", "rndis"})


def normalize_name(name: str) -> str:
    """Return the canonical mode-level name for ``name``."""

    candidate = str(name).strip().lower().replace("-", "_")
    return ALIASES.get(candidate, candidate)


def get_definition(name: str) -> FunctionDefinition:
    canonical = normalize_name(name)
    definition = FUNCTIONS.get(canonical)
    if definition is None:
        raise InvalidFunction(f"unknown USB function: {name!r}")
    return definition


def is_network_function(name: str) -> bool:
    return normalize_name(name) in NETWORK_FUNCTIONS


def validate_request(
    request: FunctionRequest,
    install_root: Path,
    strict: bool = True,
) -> FunctionRequest:
    """Normalize a request and resolve host-side paths before any writes."""

    definition = get_definition(request.name)
    options = dict(request.options)

    if definition.mode_name == "mass_storage":
        backing_file = options.get("backing_file") or options.get("file")
        if not backing_file:
            raise MassStorageBackingMissing("mass_storage requires a backing file")
        if str(backing_file) == "state/arming.img" and os.environ.get(ENV_ARMING, "").strip():
            backing_file = os.environ[ENV_ARMING].strip()
        path = Path(backing_file).expanduser()
        if not path.is_absolute():
            path = install_root / path
        if strict and not path.is_file():
            raise MassStorageBackingMissing(f"backing file does not exist: {path}")
        options["backing_file"] = str(path)

    return FunctionRequest(definition.mode_name, options)


def create_function(
    fs: FsAdapter,
    gadget_name: str,
    request: FunctionRequest,
    install_root: Path,
    strict: bool = True,
) -> str:
    """Create and configure one function directory.

    Returns the configfs function name, which is also the symlink name used
    inside ``configs/c.1``.
    """

    validated = validate_request(request, install_root, strict=strict)
    definition = get_definition(validated.name)
    function_dir = f"{gadget_name}/functions/{definition.configfs_name}"
    fs.mkdir(function_dir, parents=True, exist_ok=True)
    if definition.configure is not None:
        definition.configure(fs, function_dir, validated.options)
    return definition.configfs_name
