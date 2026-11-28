"""Composite USB gadget construction and teardown."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union
import time

from .configfs import ConfigFS, FsAdapter
from .errors import BindFailed, ConfigFSUnavailable, InvalidSpec, NoUDCFound
from .functions import (
    FunctionRequest,
    create_function,
    is_network_function,
    validate_request,
)

DEFAULT_GADGET_NAME = "platypus"
DEFAULT_INSTALL_ROOT = "/opt/platypus"


def parse_id(value: Any, field_name: str) -> int:
    """Parse a VID/PID given as int, decimal string, or ``0x`` string."""

    if isinstance(value, bool):
        raise InvalidSpec(f"{field_name} must be an integer, not a boolean")
    if isinstance(value, int):
        return value
    text = str(value).strip()
    try:
        return int(text, 0)
    except ValueError as exc:
        raise InvalidSpec(f"invalid {field_name}: {value!r}") from exc


@dataclass
class GadgetSpec:
    """Declarative description of a composite USB gadget."""

    name: str = DEFAULT_GADGET_NAME
    vid: int = 0x1D6B
    pid: int = 0x0104
    manufacturer: str = "Platypus"
    product: str = "Platypus USB Platform"
    serial: str = "0000000000000001"
    max_power: int = 250
    config_label: str = "Config 1: Platypus"
    functions: List[FunctionRequest] = field(default_factory=list)
    allow_multiple_network: bool = False
    strict_validation: bool = True
    install_root: Path = Path(DEFAULT_INSTALL_ROOT)

    def __post_init__(self) -> None:
        self.vid = parse_id(self.vid, "vid")
        self.pid = parse_id(self.pid, "pid")
        self.max_power = int(self.max_power)
        self.install_root = Path(self.install_root)

    @classmethod
    def from_mapping(
        cls,
        mapping: Dict[str, Any],
        name: str = DEFAULT_GADGET_NAME,
        install_root: Union[str, Path] = DEFAULT_INSTALL_ROOT,
    ) -> "GadgetSpec":
        """Build a spec from a mode file or a bare ``usb:`` mapping."""

        if not isinstance(mapping, dict):
            raise InvalidSpec("mode definition must be a mapping")
        usb = mapping.get("usb", mapping)
        if not isinstance(usb, dict):
            raise InvalidSpec("'usb' section must be a mapping")

        raw_functions = usb.get("functions") or []
        if not isinstance(raw_functions, list):
            raise InvalidSpec("'usb.functions' must be a list")

        functions: List[FunctionRequest] = []
        for item in raw_functions:
            if isinstance(item, str):
                functions.append(FunctionRequest(item))
            elif isinstance(item, dict):
                function_name = item.get("name") or item.get("type")
                if not function_name:
                    raise InvalidSpec("function entry needs a 'name' or 'type'")
                options = {k: v for k, v in item.items() if k not in {"name", "type"}}
                functions.append(FunctionRequest(str(function_name), options))
            else:
                raise InvalidSpec(f"invalid function entry: {item!r}")

        return cls(
            name=name,
            vid=parse_id(usb.get("vid", "0x1d6b"), "vid"),
            pid=parse_id(usb.get("pid", "0x0104"), "pid"),
            manufacturer=str(usb.get("manufacturer", "Platypus")),
            product=str(usb.get("product", "Platypus USB Platform")),
            serial=str(usb.get("serial", "0000000000000001")),
            max_power=int(usb.get("max_power", usb.get("maxpower", 250))),
            config_label=str(usb.get("config_label", "Config 1: Platypus")),
            functions=functions,
            allow_multiple_network=bool(usb.get("allow_multiple_network", False)),
            strict_validation=bool(usb.get("strict_validation", True)),
            install_root=Path(install_root),
        )


@dataclass
class GadgetStatus:
    """Snapshot of the current gadget state."""

    active: bool
    gadget: str
    udc: str = ""
    functions: List[str] = field(default_factory=list)
    device_nodes: List[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [
            f"  Gadget       : {self.gadget}",
            f"  Active       : {'yes' if self.active else 'no'}",
            f"  UDC          : {self.udc or '(none)'}",
            f"  Functions    : {', '.join(self.functions) if self.functions else '(none)'}",
            f"  Device nodes : {', '.join(self.device_nodes) if self.device_nodes else '(none)'}",
        ]
        return "\n".join(lines)


class GadgetManager:
    """Build, inspect, and tear down configfs USB gadgets."""

    def __init__(
        self,
        fs: Optional[FsAdapter] = None,
        udc: Optional[str] = None,
        retries: int = 10,
        retry_delay: float = 0.5,
        sleep_fn: Callable[[float], None] = time.sleep,
        install_root: Union[str, Path] = DEFAULT_INSTALL_ROOT,
    ) -> None:
        self.fs: FsAdapter = fs or ConfigFS()
        self.udc = udc
        self.retries = max(1, int(retries))
        self.retry_delay = float(retry_delay)
        self.sleep_fn = sleep_fn
        self.install_root = Path(install_root)

    def _validate(self, spec: GadgetSpec) -> List[FunctionRequest]:
        if not self.fs.is_dir("."):
            raise ConfigFSUnavailable(f"configfs root is unavailable: {getattr(self.fs, 'root', 'memory')}")
        if not spec.functions:
            raise InvalidSpec("a gadget must have at least one function")

        validated = [
            validate_request(request, spec.install_root, strict=spec.strict_validation)
            for request in spec.functions
        ]
        canonical = [request.name for request in validated]

        duplicates = sorted({name for name in canonical if canonical.count(name) > 1})
        if duplicates:
            raise InvalidSpec(f"duplicate USB functions: {', '.join(duplicates)}")

        if not spec.allow_multiple_network:
            networks = [name for name in canonical if is_network_function(name)]
            if len(networks) > 1:
                raise InvalidSpec(
                    "multiple network functions requested; set allow_multiple_network to override"
                )
        return validated

    def _resolve_udc(self) -> str:
        if self.udc:
            return self.udc
        available = self.fs.list_udcs()
        if not available:
            raise NoUDCFound("no USB device controller found in /sys/class/udc")
        return available[0]

    def _bind(self, spec: GadgetSpec, udc: str) -> None:
        udc_path = f"{spec.name}/UDC"
        last_error: Optional[Exception] = None
        for attempt in range(self.retries):
            try:
                self.fs.write_text(udc_path, udc)
                return
            except OSError as exc:
                last_error = exc
                if attempt + 1 < self.retries:
                    self.sleep_fn(self.retry_delay)
        raise BindFailed(f"could not bind {spec.name} to UDC {udc!r}: {last_error}") from last_error

    def apply(self, spec: GadgetSpec) -> GadgetStatus:
        """Tear down any existing gadget, build ``spec``, and bind it."""

        validated = self._validate(spec)
        udc = self._resolve_udc()

        self.teardown(spec.name)

        gadget = spec.name
        self.fs.mkdir(gadget, exist_ok=True)
        self.fs.write_text(f"{gadget}/idVendor", f"0x{spec.vid:04x}")
        self.fs.write_text(f"{gadget}/idProduct", f"0x{spec.pid:04x}")
        self.fs.write_text(f"{gadget}/bcdDevice", "0x0100")
        self.fs.write_text(f"{gadget}/bcdUSB", "0x0200")

        self.fs.mkdir(f"{gadget}/strings/0x409", parents=True, exist_ok=True)
        self.fs.write_text(f"{gadget}/strings/0x409/serialnumber", spec.serial)
        self.fs.write_text(f"{gadget}/strings/0x409/manufacturer", spec.manufacturer)
        self.fs.write_text(f"{gadget}/strings/0x409/product", spec.product)

        self.fs.mkdir(f"{gadget}/functions", exist_ok=True)

        config = f"{gadget}/configs/c.1"
        self.fs.mkdir(config, parents=True, exist_ok=True)
        self.fs.write_text(f"{config}/MaxPower", str(spec.max_power))
        self.fs.mkdir(f"{config}/strings/0x409", parents=True, exist_ok=True)
        self.fs.write_text(f"{config}/strings/0x409/configuration", spec.config_label)

        for request in validated:
            function_name = create_function(
                self.fs,
                gadget,
                request,
                spec.install_root,
                strict=spec.strict_validation,
            )
            self.fs.symlink(
                f"{gadget}/functions/{function_name}",
                f"{config}/{function_name}",
            )

        self._bind(spec, udc)
        return self.status(spec.name)

    def teardown(self, name: str = DEFAULT_GADGET_NAME) -> None:
        """Unbind and remove a gadget.  Missing paths are ignored."""

        if not self.fs.exists(name):
            return
        udc_path = f"{name}/UDC"
        if self.fs.exists(udc_path):
            try:
                self.fs.write_text(udc_path, "")
            except OSError:
                pass

        # configfs will not rmdir a function while a config symlink still
        # references it (EBUSY).  Unlink config symlinks first.
        config = f"{name}/configs/c.1"
        if self.fs.is_dir(config):
            for child in self.fs.iterdir(config):
                path = f"{config}/{child}"
                if self.fs.is_symlink(path):
                    self.fs.unlink(path)

        self.fs.rmtree(name)

    def status(self, name: str = DEFAULT_GADGET_NAME) -> GadgetStatus:
        """Return a read-only snapshot of gadget state."""

        if not self.fs.exists(name):
            return GadgetStatus(active=False, gadget=name)

        udc = ""
        udc_path = f"{name}/UDC"
        if self.fs.exists(udc_path):
            try:
                udc = self.fs.read_text(udc_path).strip()
            except OSError:
                udc = ""

        functions: List[str] = []
        config = f"{name}/configs/c.1"
        if self.fs.is_dir(config):
            for child in self.fs.iterdir(config):
                path = f"{config}/{child}"
                if self.fs.is_symlink(path):
                    functions.append(child)

        return GadgetStatus(
            active=bool(udc),
            gadget=name,
            udc=udc,
            functions=sorted(functions),
            device_nodes=self._device_nodes(),
        )

    @staticmethod
    def _device_nodes() -> List[str]:
        nodes: List[str] = []
        for pattern in ("/dev/hidg*", "/dev/ttyGS*"):
            nodes.extend(str(path) for path in Path("/").glob(pattern.lstrip("/")))
        if Path("/sys/class/net/usb0").exists():
            nodes.append("/sys/class/net/usb0")
        return sorted(nodes)
