"""Preflight diagnostics for the USB gadget engine.

These checks cover the host prerequisites that the gadget engine cannot
create itself: a visible UDC, a mounted configfs, a loaded libcomposite
module, and the right firmware overlay settings.  They are available via
``platypus gadget check`` so problems show up as clear messages instead of
a low-level configfs error during ``apply``.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

DEFAULT_UDC_ROOT = Path("/sys/class/udc")
DEFAULT_CONFIGFS_ROOT = Path("/sys/kernel/config")
DEFAULT_GADGET_ROOT = Path("/sys/kernel/config/usb_gadget")
DEFAULT_MODULES_ROOT = Path("/sys/module")
DEFAULT_CONFIG_TXT = Path("/boot/firmware/config.txt")
DEFAULT_CMDLINE = Path("/boot/firmware/cmdline.txt")


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str

    def render(self) -> str:
        status = "PASS" if self.ok else "FAIL"
        return f"  [{status}] {self.name}: {self.detail}"


def _udc_check(udc_root: Path) -> CheckResult:
    try:
        udcs = sorted(child.name for child in udc_root.iterdir()) if udc_root.is_dir() else []
    except OSError as exc:
        return CheckResult("USB device controller", False, f"cannot read {udc_root}: {exc}")
    if udcs:
        return CheckResult("USB device controller", True, ", ".join(udcs))
    return CheckResult(
        "USB device controller",
        False,
        f"none in {udc_root}; add dtoverlay=dwc2 under [all] and reboot",
    )


def _configfs_check(configfs_root: Path, gadget_root: Path) -> List[CheckResult]:
    results: List[CheckResult] = []
    if configfs_root.is_mount():
        results.append(CheckResult("configfs mounted", True, str(configfs_root)))
    else:
        results.append(
            CheckResult(
                "configfs mounted",
                False,
                f"{configfs_root} is not a mount point; run 'sudo mount -t configfs none {configfs_root}'",
            )
        )
    if gadget_root.is_dir():
        results.append(CheckResult("usb_gadget configfs root", True, str(gadget_root)))
    else:
        results.append(
            CheckResult(
                "usb_gadget configfs root",
                False,
                f"{gadget_root} missing; load libcomposite (module or /etc/modules) and reboot",
            )
        )
    return results


def _module_check(name: str, modules_root: Path) -> CheckResult:
    loaded = (modules_root / name).is_dir()
    if loaded:
        return CheckResult(f"{name} module", True, "loaded")
    return CheckResult(f"{name} module", False, f"not loaded; run 'sudo modprobe {name}'")


def _overlay_enabled(config_txt: Path) -> CheckResult:
    if not config_txt.is_file():
        return CheckResult("dwc2 overlay", False, f"cannot read {config_txt}")

    section = ""
    found = False
    try:
        for raw in config_txt.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line
                continue
            if line.startswith("dtoverlay=dwc2") and section in {"", "[all]"}:
                found = True
                break
    except OSError as exc:
        return CheckResult("dwc2 overlay", False, f"cannot read {config_txt}: {exc}")

    if found:
        return CheckResult("dwc2 overlay", True, "enabled in global/[all] section")
    return CheckResult(
        "dwc2 overlay",
        False,
        "missing or inside a board-specific section; add 'dtoverlay=dwc2' under [all] and reboot",
    )


def _legacy_gadget_check(cmdline: Path) -> CheckResult:
    if not cmdline.is_file():
        return CheckResult("legacy g_ether", True, f"no {cmdline} to inspect")
    try:
        text = cmdline.read_text(encoding="utf-8")
    except OSError as exc:
        return CheckResult("legacy g_ether", False, f"cannot read {cmdline}: {exc}")
    if "g_ether" in text:
        return CheckResult(
            "legacy g_ether", False, "present in cmdline.txt; remove it or configfs gadgets will conflict"
        )
    return CheckResult("legacy g_ether", True, "not present")


def run_preflight(
    *,
    udc_root: Path = DEFAULT_UDC_ROOT,
    configfs_root: Path = DEFAULT_CONFIGFS_ROOT,
    gadget_root: Path = DEFAULT_GADGET_ROOT,
    modules_root: Path = DEFAULT_MODULES_ROOT,
    config_txt: Path = DEFAULT_CONFIG_TXT,
    cmdline: Path = DEFAULT_CMDLINE,
) -> List[CheckResult]:
    """Return all prerequisite check results in display order."""

    results = [_udc_check(udc_root)]
    results.extend(_configfs_check(configfs_root, gadget_root))
    results.append(_module_check("libcomposite", modules_root))
    results.append(_module_check("dwc2", modules_root))
    results.append(_overlay_enabled(config_txt))
    results.append(_legacy_gadget_check(cmdline))
    return results


def all_pass(results: List[CheckResult]) -> bool:
    return all(result.ok for result in results)
