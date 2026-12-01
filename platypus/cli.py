#!/usr/bin/env python3
"""Platypus command-line interface."""

import argparse
from copy import deepcopy
from pathlib import Path
import sys
from typing import Any, List, Optional

from . import __version__
from .gadget import (
    BUILTIN_PROFILES,
    ConfigFS,
    GadgetManager,
    GadgetSpec,
    MemoryFS,
    all_pass,
    get_builtin_profile,
    load_profile,
    run_preflight,
)
from .bluetooth import BluetoothError, BluetoothManager
from .config import load_config
from .deps import DependencyError, DependencyManager
from .gadget.errors import GadgetError, InvalidSpec
from .gadget.functions import FUNCTIONS
from .gadget.manager import DEFAULT_GADGET_NAME, DEFAULT_INSTALL_ROOT, parse_id
from .log import record
from .modes import (
    DEFAULT_MODE_NAME,
    ModeError,
    list_modes,
    read_staged_mode,
    staged_mode_or_default,
)
from .orchestrator import BOOT_STAGE_ALL, BOOT_STAGE_GADGET, BOOT_STAGES, Orchestrator, read_current_mode
from .requirements import (
    CAPABILITIES,
    default_probe,
    describe_missing,
    header_requirements,
    payload_requirements,
)
from .paths import runtime_paths
from .payloads import (
    PAYLOAD_SUFFIXES,
    TYPE_ALIASES,
    PayloadContext,
    PayloadError,
    PayloadResult,
    PayloadRunner,
    infer_payload_type,
    validate_script,
)
from .staging import (
    clear_staged_payload,
    payload_display_path,
    read_staged_payload,
    staged_payload_file,
    write_staged_payload,
)
from .web.errors import WebError
from .web.server import serve
from .wifi import WifiError, WifiManager


def _arg_id(value: str) -> int:
    try:
        return parse_id(value, "USB ID")
    except InvalidSpec as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def cmd_version(_args: argparse.Namespace) -> int:
    print(f"Platypus {__version__}")
    return 0


def _staged_mode_file(root: Path) -> Path:
    return root / "modes" / "staged"


def _current_mode_file(root: Path) -> Path:
    return runtime_paths(root).state_dir / "current_mode"


def _staged_mode_display(root: Path) -> tuple[Optional[str], bool]:
    """Return ``(name, is_default)`` for the next-boot mode."""

    staged = read_staged_mode(root / "modes")
    if staged:
        return staged, False
    fallback = staged_mode_or_default(root / "modes")
    return fallback, bool(fallback)


def cmd_status(args: argparse.Namespace) -> int:
    root = Path(getattr(args, "root", DEFAULT_INSTALL_ROOT))
    cfg = load_config(root)
    print("Platypus status")
    print(f"  Version       : {__version__}")
    staged, is_default = _staged_mode_display(root)
    staged_label = staged or "(not set)"
    if is_default:
        staged_label += " (default)"
    print(f"  Staged mode   : {staged_label} (next boot)")
    payload = read_staged_payload(root)
    print(
        "  Staged payload: "
        + (payload_display_path(payload) if payload else "(none)")
    )
    current = read_current_mode(root)
    print(f"  Current mode  : {current or '(none)'} (USB gadget right now)")
    print(f"  Bluetooth UI  : {cfg.web_url() if cfg.web.enabled else 'disabled'}")
    print("USB gadget:")
    try:
        print(GadgetManager(install_root=root).status().render())
    except GadgetError as exc:
        print(f"  Gadget status unavailable: {exc}")
    return 0


def _config_for(args: argparse.Namespace):
    return load_config(getattr(args, "root", DEFAULT_INSTALL_ROOT))


def cmd_bluetooth_status(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    if not cfg.bluetooth.enabled:
        print("Bluetooth is disabled in config")
        return 0
    manager = BluetoothManager(cfg.bluetooth)
    print(f"Bluetooth name: {manager.device_name()}")
    print(manager.status().render())
    print(f"  Web UI        : {cfg.web_url()}")
    return 0


def cmd_bluetooth_configure(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    try:
        name = BluetoothManager(cfg.bluetooth).configure_adapter()
    except BluetoothError as exc:
        return _handle_error(exc)
    print(f"Bluetooth adapter configured as {name}")
    return 0


def cmd_bluetooth_network_start(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    try:
        status = BluetoothManager(cfg.bluetooth).start_network()
    except BluetoothError as exc:
        return _handle_error(exc)
    print("Bluetooth PAN started")
    print(status.render())
    return 0


def cmd_bluetooth_network_stop(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    try:
        BluetoothManager(cfg.bluetooth).stop_network()
    except BluetoothError as exc:
        return _handle_error(exc)
    print("Bluetooth PAN stopped")
    return 0


def cmd_bluetooth_start(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    manager = BluetoothManager(cfg.bluetooth)
    try:
        status = manager.start_network()
        print("Bluetooth PAN started")
        print(status.render())
        print(f"Web UI: {cfg.web_url()}")
        if not getattr(args, "no_web", False):
            serve(cfg, host=getattr(args, "host", None), port=getattr(args, "port", None))
    except (BluetoothError, WebError, OSError) as exc:
        return _handle_error(exc)
    return 0


def cmd_bluetooth_stop(args: argparse.Namespace) -> int:
    return cmd_bluetooth_network_stop(args)


def cmd_bluetooth_web(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    try:
        serve(cfg, host=getattr(args, "host", None), port=getattr(args, "port", None))
    except (WebError, OSError) as exc:
        return _handle_error(exc)
    return 0


def cmd_bluetooth_trust(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    trusted = bool(getattr(args, "trusted", True))
    try:
        path = BluetoothManager(cfg.bluetooth).set_device_trusted(args.address, trusted)
    except BluetoothError as exc:
        return _handle_error(exc)
    state = "trusted" if trusted else "untrusted"
    print(f"Bluetooth device {args.address.strip().upper()} {state} ({path})")
    return 0


def cmd_state(args: argparse.Namespace) -> int:
    """Show or create the runtime write paths used by the services."""

    root = Path(getattr(args, "root", DEFAULT_INSTALL_ROOT))
    paths = runtime_paths(root)
    if getattr(args, "prepare", False):
        paths.prepare()
    print(paths.render())
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    """Fetch and apply external modules declared in ``deps.yaml``."""

    root = Path(getattr(args, "root", DEFAULT_INSTALL_ROOT))
    manager = DependencyManager(root)
    try:
        if getattr(args, "status", False):
            print(manager.status())
            return 0
        result = manager.update(
            dry_run=getattr(args, "dry_run", False),
            module=getattr(args, "module", None),
        )
    except DependencyError as exc:
        return _handle_error(exc)
    print(result.render())
    return 0 if result.ok else 1


def _wifi_manager(args: argparse.Namespace) -> WifiManager:
    return WifiManager(_config_for(args).wifi)


def cmd_wifi_status(args: argparse.Namespace) -> int:
    try:
        print(_wifi_manager(args).status().render())
    except (WifiError, OSError) as exc:
        return _handle_error(exc)
    return 0


def cmd_wifi_configure(args: argparse.Namespace) -> int:
    manager = _wifi_manager(args)
    try:
        psk = (
            manager.set_psk(args.psk)
            if getattr(args, "psk", None)
            else manager.ensure_psk(regenerate=getattr(args, "regenerate", False))
        )
        status = manager.status()
    except (WifiError, OSError) as exc:
        return _handle_error(exc)
    print(f"Wi-Fi SSID: {status.ssid}")
    print(f"WPA2-PSK  : {psk}")
    return 0


def cmd_wifi_psk(args: argparse.Namespace) -> int:
    try:
        print(_wifi_manager(args).ensure_psk())
    except (WifiError, OSError) as exc:
        return _handle_error(exc)
    return 0


def cmd_wifi_start(args: argparse.Namespace) -> int:
    try:
        status = _wifi_manager(args).start()
    except (WifiError, OSError) as exc:
        return _handle_error(exc)
    print("Wi-Fi AP started")
    print(status.render())
    return 0


def cmd_wifi_stop(args: argparse.Namespace) -> int:
    try:
        _wifi_manager(args).stop()
    except (WifiError, OSError) as exc:
        return _handle_error(exc)
    print("Wi-Fi AP stopped")
    return 0


def cmd_boot(args: argparse.Namespace) -> int:
    """Called by systemd: apply the staged gadget, then run payloads (separate unit)."""
    stage = BOOT_STAGE_GADGET if getattr(args, "no_payloads", False) else args.stage
    try:
        orchestrator = Orchestrator(getattr(args, "root", DEFAULT_INSTALL_ROOT))
        result = orchestrator.run(stage)
    except (ModeError, GadgetError, PayloadError, OSError) as exc:
        return _handle_error(exc)
    print(result.render())
    return 1 if result.has_failures else 0


def _display_support():
    """Import e-Paper support only when a display command is used."""

    try:
        from .display import (
            EPaperPanel,
            PanelError,
            gather_status,
            render,
            write_preview,
        )
        from .display.service import run_loop
    except ImportError as exc:
        raise RuntimeError(
            "e-Paper support needs Pillow; install it with install.sh --display"
        ) from exc
    return EPaperPanel, PanelError, gather_status, render, write_preview, run_loop


def cmd_display_preview(args: argparse.Namespace) -> int:
    try:
        _, _, gather_status, _, write_preview, _ = _display_support()
    except RuntimeError as exc:
        return _handle_error(exc)
    root = _config_for(args).root
    out = Path(args.out) if args.out else runtime_paths(root).state_dir / "display-preview.png"
    if not out.is_absolute():
        out = Path.cwd() / out
    path = write_preview(gather_status(root), out)
    print(f"Preview written to {path} (no hardware touched)")
    return 0


def cmd_display_show(args: argparse.Namespace) -> int:
    try:
        EPaperPanel, PanelError, gather_status, render, _, _ = _display_support()
    except RuntimeError as exc:
        return _handle_error(exc)
    cfg = _config_for(args)
    try:
        EPaperPanel(cfg.display.model).show(render(gather_status(cfg.root)))
    except PanelError as exc:
        return _handle_error(exc)
    print(f"Shown on the {cfg.display.model} panel.")
    return 0


def cmd_display_run(args: argparse.Namespace) -> int:
    cfg = _config_for(args)
    if not cfg.display.enabled:
        print("Display is disabled (display.enabled: false in config/config.yaml).")
        return 0
    try:
        EPaperPanel, PanelError, _, _, _, run_loop = _display_support()
        panel = EPaperPanel(cfg.display.model)
    except (RuntimeError, PanelError) as exc:
        return _handle_error(exc)
    return run_loop(cfg.root, panel, cfg.display.interval)


def cmd_capabilities(args: argparse.Namespace) -> int:
    root = Path(args.root)
    probe = default_probe(root)
    print("Capabilities (what payloads can rely on right now)")
    for name in sorted(CAPABILITIES):
        state = probe.check(name)
        status = "ready  " if state.ready else "missing"
        print(f"  {status} {name:11} {state.detail}")
    return 0


def cmd_payload_requirements(args: argparse.Namespace) -> int:
    root = Path(args.root)
    path = Path(args.file).expanduser()
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        return _handle_error(PayloadError(f"payload file does not exist: {path}"))
    try:
        entry = {"file": str(path)}
        header = header_requirements(path)
        names = payload_requirements(entry, root)
    except ValueError as exc:
        return _handle_error(PayloadError(str(exc)))
    print(f"Requirements for {path}")
    if not names:
        print("  (none declared; add a 'REM requires: hid' or '# requires: network' line)")
        return 0
    print(f"  declared in file: {', '.join(header) or '(none)'}")
    probe = default_probe(root)
    for name in names:
        state = probe.check(name)
        status = "ready  " if state.ready else "missing"
        print(f"  {status} {name:11} {state.detail}")
    return 0


def _add_spec_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("profile", nargs="?", help="built-in profile name")
    parser.add_argument("--functions", help="comma-separated functions, e.g. hid,ecm")
    parser.add_argument("--profile-file", help="YAML profile/mode file")
    parser.add_argument("--gadget", default=None, help="configfs gadget directory name")
    parser.add_argument("--vid", type=_arg_id, default=None, help="USB vendor ID")
    parser.add_argument("--pid", type=_arg_id, default=None, help="USB product ID")
    parser.add_argument("--manufacturer", default=None)
    parser.add_argument("--product", default=None)
    parser.add_argument("--serial", default=None)
    parser.add_argument("--max-power", type=int, default=None)
    parser.add_argument(
        "--allow-multiple-network",
        action="store_true",
        help="allow ecm and rndis in the same composite gadget",
    )


def _spec_from_args(args: argparse.Namespace, *, strict: bool = True) -> GadgetSpec:
    gadget_name = getattr(args, "gadget", None) or DEFAULT_GADGET_NAME

    if getattr(args, "profile_file", None):
        spec = load_profile(Path(args.profile_file), name=gadget_name)
    elif getattr(args, "functions", None):
        names: List[str] = [item.strip() for item in args.functions.split(",") if item.strip()]
        from .gadget.functions import FunctionRequest

        spec = GadgetSpec(
            name=gadget_name,
            functions=[FunctionRequest(name) for name in names],
        )
    elif getattr(args, "profile", None):
        spec = deepcopy(get_builtin_profile(args.profile))
    else:
        raise GadgetError("choose a profile, --functions, or --profile-file")

    spec.name = gadget_name
    spec.strict_validation = strict

    overrides = {
        "vid": args.vid,
        "pid": args.pid,
        "manufacturer": args.manufacturer,
        "product": args.product,
        "serial": args.serial,
        "max_power": args.max_power,
    }
    for key, value in overrides.items():
        if value is not None:
            setattr(spec, key, value)
    if getattr(args, "allow_multiple_network", False):
        spec.allow_multiple_network = True
    return spec


def _handle_error(exc: Exception) -> int:
    print(f"error: {exc}", file=sys.stderr)
    return 1


def cmd_gadget_list(args: argparse.Namespace) -> int:
    print("USB functions:")
    for name, definition in sorted(FUNCTIONS.items()):
        aliases = f" (aliases: {', '.join(definition.aliases)})" if definition.aliases else ""
        print(f"  {name:14} {definition.configfs_name:18} {definition.description}{aliases}")

    print("Built-in profiles:")
    for name, spec in sorted(BUILTIN_PROFILES.items()):
        functions = ", ".join(request.name for request in spec.functions)
        print(f"  {name:14} {functions}")

    try:
        udcs = ConfigFS().list_udcs()
    except OSError as exc:
        udcs = []
        print(f"  UDC discovery failed: {exc}")
    print(f"UDCs: {', '.join(udcs) if udcs else '(none detected)'}")
    return 0


def cmd_gadget_check(_args: argparse.Namespace) -> int:
    results = run_preflight()
    print("Gadget preflight checks:")
    for result in results:
        print(result.render())
    if all_pass(results):
        print("All checks passed – ready to apply a gadget profile.")
        return 0
    print("One or more checks failed; see docs/usb-gadget-engine.md for fixes.", file=sys.stderr)
    return 1


def cmd_gadget_status(args: argparse.Namespace) -> int:
    try:
        manager = GadgetManager()
        print(manager.status(args.gadget or DEFAULT_GADGET_NAME).render())
        return 0
    except (GadgetError, OSError) as exc:
        return _handle_error(exc)


def cmd_gadget_plan(args: argparse.Namespace) -> int:
    try:
        spec = _spec_from_args(args, strict=False)
        fake = MemoryFS(udcs=["plan-udc"])
        manager = GadgetManager(
            fs=fake,
            udc="plan-udc",
            retries=1,
            sleep_fn=lambda _seconds: None,
            install_root=spec.install_root,
        )
        manager.apply(spec)
        print(f"Dry-run plan for profile gadget {spec.name!r}:")
        for operation in fake.operations:
            print(f"  {operation.render()}")
        return 0
    except (GadgetError, OSError) as exc:
        return _handle_error(exc)


def cmd_gadget_apply(args: argparse.Namespace) -> int:
    try:
        spec = _spec_from_args(args)
        manager = GadgetManager(install_root=spec.install_root)
        status = manager.apply(spec)
        print("Gadget applied:")
        print(status.render())
        return 0
    except (GadgetError, OSError) as exc:
        return _handle_error(exc)


def cmd_gadget_teardown(args: argparse.Namespace) -> int:
    try:
        name = args.gadget or DEFAULT_GADGET_NAME
        GadgetManager().teardown(name)
        print(f"Gadget {name!r} torn down (if it existed).")
        return 0
    except (GadgetError, OSError) as exc:
        return _handle_error(exc)


def _add_root_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", default=DEFAULT_INSTALL_ROOT, help="Platypus install root")


def cmd_mode_list(args: argparse.Namespace) -> int:
    root = Path(args.root)
    modes = list_modes(root / "modes", install_root=root)
    staged, is_default = _staged_mode_display(root)
    print(f"Modes in {root}/modes:")
    for mode in modes:
        marker = " *" if mode.name == staged else ""
        functions = ", ".join(request.name for request in mode.usb.functions) or "(none)"
        print(f"  {mode.name:14} {functions}{marker}")
    if not modes:
        print("  (none)")
    label = staged or "(not set)"
    if is_default:
        label += " (default)"
    print(f"Staged for next boot: {label}")
    print(f"  Pointer: {_staged_mode_file(root)}")
    return 0


def cmd_mode_staged(args: argparse.Namespace) -> int:
    root = Path(args.root)
    staged, is_default = _staged_mode_display(root)
    payload = read_staged_payload(root)
    current = read_current_mode(root)

    print("Staged (next boot)")
    print(f"  Mode        : {staged or '(not set)'}{' (default)' if is_default else ''}")
    print(f"  Mode file   : {_staged_mode_file(root)}")
    print(
        "  Payload     : "
        + (payload_display_path(payload) if payload else "(none)")
    )
    payload_file = staged_payload_file(root)
    print(
        f"  Payload file: {payload_file}"
        + ("" if payload else " (absent)")
    )
    print("Current (USB gadget right now)")
    print(f"  Mode        : {current or '(none)'}")
    print(f"  State file  : {_current_mode_file(root)}")
    return 0


def cmd_mode_current(args: argparse.Namespace) -> int:
    current = read_current_mode(Path(args.root))
    print(current or "(none)")
    return 0


def cmd_mode_stage(args: argparse.Namespace) -> int:
    root = Path(args.root)
    try:
        path = Orchestrator(root).set_staged_mode(args.name)
    except (ModeError, GadgetError, OSError) as exc:
        return _handle_error(exc)
    print(f"Staged mode set to {args.name!r} for the next boot.")
    print(f"  Mode file: {path}")
    payload = read_staged_payload(root)
    if payload:
        print(
            "  Queued payload still staged: "
            f"{payload_display_path(payload)} ({staged_payload_file(root)})"
        )
    else:
        print("  Queued payload: (none)")
    return 0


def cmd_mode_reset(args: argparse.Namespace) -> int:
    """Stage the empty stealth mode and clear any queued payload."""

    root = Path(args.root)
    try:
        path = Orchestrator(root).set_staged_mode(DEFAULT_MODE_NAME)
    except (ModeError, GadgetError, OSError) as exc:
        return _handle_error(exc)
    removed = clear_staged_payload(root)
    print(f"Staged mode reset to {DEFAULT_MODE_NAME!r} ({path}).")
    print("Queued payload: " + ("cleared" if removed else "(none)"))
    return 0


def cmd_mode_show(args: argparse.Namespace) -> int:
    try:
        mode = Orchestrator(args.root).load_mode(args.name)
    except (ModeError, GadgetError, OSError) as exc:
        return _handle_error(exc)
    print(mode.summary())
    return 0


def cmd_mode_apply(args: argparse.Namespace) -> int:
    try:
        result = Orchestrator(args.root).apply_mode(args.name)
    except (ModeError, GadgetError, OSError) as exc:
        return _handle_error(exc)
    print(f"Mode {result.mode!r} is current:")
    if result.gadget is not None:
        print(result.gadget.render())
    return 0


def cmd_payload_validate(args: argparse.Namespace) -> int:
    payload_type = (args.type or infer_payload_type(args.file)).lower()
    path = Path(args.file).expanduser()
    if not path.is_absolute():
        path = Path(args.root) / path
    if not path.is_file():
        return _handle_error(PayloadError(f"payload file does not exist: {path}"))
    try:
        if payload_type in {"ducky", "duckyscript"}:
            commands = validate_script(path.read_text(encoding="utf-8"))
            print(f"DuckyScript OK: {path} ({len(commands)} commands)")
        else:
            print(f"{payload_type} payload OK: {path}")
    except (PayloadError, OSError) as exc:
        return _handle_error(exc)
    return 0


def cmd_payload_run(args: argparse.Namespace) -> int:
    payload_type = (args.type or infer_payload_type(args.file)).lower()
    payload: dict = {"type": payload_type, "file": args.file}
    if getattr(args, "arg", None):
        payload["args"] = args.arg
    if getattr(args, "device", None):
        payload["device"] = args.device
    context = PayloadContext(args.root, mode_name=getattr(args, "mode", None) or "manual")
    try:
        names = payload_requirements(payload, args.root)
    except ValueError as exc:
        return _handle_error(PayloadError(str(exc)))
    missing = [state for state in default_probe(args.root).check_all(names) if not state.ready]
    if missing:
        result = PayloadResult(
            payload_type, args.file, False, error=describe_missing(missing, 0)
        )
    else:
        result = PayloadRunner(context).run_one(payload)
    print(result.render())
    return 0 if result.ok else 1


def _payload_stage_reference(root: str, raw: str) -> str:
    payloads_dir = (Path(root) / "payloads").resolve()
    raw_path = Path(raw).expanduser()
    candidates = (
        [raw_path]
        if raw_path.is_absolute()
        else [Path(root) / raw_path, payloads_dir / raw_path]
    )
    for candidate in candidates:
        resolved = candidate.resolve()
        if not resolved.is_file():
            continue
        try:
            relative = resolved.relative_to(payloads_dir)
        except ValueError:
            continue
        if resolved.suffix.lower() not in PAYLOAD_SUFFIXES:
            raise PayloadError(
                "unsupported payload extension; use one of "
                + ", ".join(PAYLOAD_SUFFIXES)
            )
        return f"payloads/{relative.as_posix()}"
    raise PayloadError(f"payload file does not exist under {payloads_dir}: {raw}")


def cmd_payload_stage(args: argparse.Namespace) -> int:
    try:
        reference = _payload_stage_reference(args.root, args.file)
    except PayloadError as exc:
        return _handle_error(exc)
    write_staged_payload(args.root, reference)
    print(f"Staged for next boot: {reference}")
    return 0


def cmd_payload_unstage(args: argparse.Namespace) -> int:
    if clear_staged_payload(args.root):
        print("Staged payload cleared")
    else:
        print("No payload staged")
    return 0


def cmd_payload_staged(args: argparse.Namespace) -> int:
    staged = read_staged_payload(args.root)
    print(staged or "No payload staged")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="platypus",
        description="Platypus – USB attack & automation platform for Raspberry Pi Zero",
    )
    parser.add_argument("--version", action="store_true", help="Show version")

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("version", help="Show version")
    status = sub.add_parser("status", help="Show current status")
    _add_root_argument(status)
    boot = sub.add_parser("boot", help="Boot-time orchestrator (used by systemd)")
    _add_root_argument(boot)
    boot.add_argument(
        "--stage",
        choices=BOOT_STAGES,
        default=BOOT_STAGE_ALL,
        help="gadget: apply the staged USB gadget only; payloads: run the current "
        "mode's payloads and on_finish; all: both (default)",
    )
    boot.add_argument(
        "--no-payloads",
        action="store_true",
        help="apply the gadget without running payloads (same as --stage gadget)",
    )

    state = sub.add_parser("state", help="Inspect runtime write paths")
    state.add_argument(
        "--prepare",
        action="store_true",
        help="create the runtime directories before printing them",
    )
    _add_root_argument(state)
    state.set_defaults(handler=cmd_state)

    update = sub.add_parser("update", help="Update external modules from deps.yaml")
    update.add_argument("--dry-run", action="store_true", help="print the update plan only")
    update.add_argument("--status", action="store_true", help="show cached module revisions")
    update.add_argument("--module", default=None, help="update only this module name")
    _add_root_argument(update)
    update.set_defaults(handler=cmd_update)

    gadget = sub.add_parser("gadget", help="Inspect and manage USB gadgets")
    gadget_sub = gadget.add_subparsers(dest="gadget_command")

    gadget_list = gadget_sub.add_parser("list", help="List functions, profiles and UDCs")
    gadget_list.set_defaults(handler=cmd_gadget_list)

    gadget_check = gadget_sub.add_parser("check", help="Check USB gadget prerequisites")
    gadget_check.set_defaults(handler=cmd_gadget_check)

    gadget_status = gadget_sub.add_parser("status", help="Show active gadget")
    gadget_status.add_argument("--gadget", default=None)
    gadget_status.set_defaults(handler=cmd_gadget_status)

    gadget_plan = gadget_sub.add_parser("plan", help="Dry-run a gadget profile")
    _add_spec_arguments(gadget_plan)
    gadget_plan.set_defaults(handler=cmd_gadget_plan)

    gadget_apply = gadget_sub.add_parser("apply", help="Build and bind a gadget")
    _add_spec_arguments(gadget_apply)
    gadget_apply.set_defaults(handler=cmd_gadget_apply)

    gadget_teardown = gadget_sub.add_parser("teardown", help="Unbind and remove a gadget")
    gadget_teardown.add_argument("--gadget", default=None)
    gadget_teardown.set_defaults(handler=cmd_gadget_teardown)

    mode = sub.add_parser("mode", help="Inspect and select boot modes")
    mode_sub = mode.add_subparsers(dest="mode_command")

    mode_list = mode_sub.add_parser("list", help="List available modes")
    _add_root_argument(mode_list)
    mode_list.set_defaults(handler=cmd_mode_list)

    mode_staged = mode_sub.add_parser(
        "staged",
        aliases=["active"],
        help="Show the staged mode, queued payload and pointer files",
    )
    _add_root_argument(mode_staged)
    mode_staged.set_defaults(handler=cmd_mode_staged)

    mode_current = mode_sub.add_parser(
        "current", help="Show the mode whose gadget is attached right now"
    )
    _add_root_argument(mode_current)
    mode_current.set_defaults(handler=cmd_mode_current)

    mode_stage = mode_sub.add_parser(
        "stage",
        aliases=["set"],
        help="Stage a mode for the next boot (persists until changed)",
    )
    mode_stage.add_argument("name", help="mode name")
    _add_root_argument(mode_stage)
    mode_stage.set_defaults(handler=cmd_mode_stage)

    mode_reset = mode_sub.add_parser(
        "reset",
        help=f"Stage the empty {DEFAULT_MODE_NAME!r} mode and clear the queued payload",
    )
    _add_root_argument(mode_reset)
    mode_reset.set_defaults(handler=cmd_mode_reset)

    mode_show = mode_sub.add_parser("show", help="Show a parsed mode")
    mode_show.add_argument("name", help="mode name")
    _add_root_argument(mode_show)
    mode_show.set_defaults(handler=cmd_mode_show)

    mode_apply = mode_sub.add_parser("apply", help="Apply a mode's gadget now")
    mode_apply.add_argument("name", help="mode name")
    _add_root_argument(mode_apply)
    mode_apply.set_defaults(handler=cmd_mode_apply)

    payload = sub.add_parser("payload", help="Inspect and run payloads")
    payload_sub = payload.add_subparsers(dest="payload_command")

    payload_validate = payload_sub.add_parser("validate", help="Parse/check a payload file")
    payload_validate.add_argument("file", help="payload path (absolute or relative to --root)")
    payload_validate.add_argument("--type", choices=sorted(set(TYPE_ALIASES.values())), default=None)
    _add_root_argument(payload_validate)
    payload_validate.set_defaults(handler=cmd_payload_validate)

    payload_requirements_parser = payload_sub.add_parser(
        "requirements", help="Show what a payload needs and whether it is ready now"
    )
    payload_requirements_parser.add_argument("file", help="payload path (absolute or relative to --root)")
    _add_root_argument(payload_requirements_parser)
    payload_requirements_parser.set_defaults(handler=cmd_payload_requirements)

    display = sub.add_parser("display", help="Waveshare e-Paper status screen")
    display_sub = display.add_subparsers(dest="display_command")
    display_preview = display_sub.add_parser(
        "preview", help="Render the status to a PNG (no hardware needed)"
    )
    display_preview.add_argument("--out", default=None, help="output PNG path")
    _add_root_argument(display_preview)
    display_preview.set_defaults(handler=cmd_display_preview)
    display_show = display_sub.add_parser("show", help="Refresh the panel once now")
    _add_root_argument(display_show)
    display_show.set_defaults(handler=cmd_display_show)
    display_run = display_sub.add_parser(
        "run", help="Keep the panel in step with the device (used by platypus-display.service)"
    )
    _add_root_argument(display_run)
    display_run.set_defaults(handler=cmd_display_run)

    capabilities = sub.add_parser(
        "capabilities", help="Show which hardware capabilities are ready now"
    )
    _add_root_argument(capabilities)
    capabilities.set_defaults(handler=cmd_capabilities)

    payload_run = payload_sub.add_parser("run", help="Run a single payload")
    payload_run.add_argument("file", help="payload path (absolute or relative to --root)")
    payload_run.add_argument("--type", choices=sorted(set(TYPE_ALIASES.values())), default=None)
    payload_run.add_argument("--mode", default=None, help="mode name exposed to the payload")
    payload_run.add_argument("--arg", action="append", help="argument passed to a Python/Bash payload")
    payload_run.add_argument("--device", default=None, help="HID device for DuckyScript")
    _add_root_argument(payload_run)
    payload_run.set_defaults(handler=cmd_payload_run)

    payload_stage = payload_sub.add_parser(
        "stage", help="Stage one payload to run after the next boot"
    )
    payload_stage.add_argument("file", help="payload path under payloads/")
    _add_root_argument(payload_stage)
    payload_stage.set_defaults(handler=cmd_payload_stage)

    payload_unstage = payload_sub.add_parser("unstage", help="Clear the staged payload")
    _add_root_argument(payload_unstage)
    payload_unstage.set_defaults(handler=cmd_payload_unstage)

    payload_staged = payload_sub.add_parser("staged", help="Show the staged payload")
    _add_root_argument(payload_staged)
    payload_staged.set_defaults(handler=cmd_payload_staged)

    bluetooth = sub.add_parser("bluetooth", help="Bluetooth adapter, PAN and web UI")
    bluetooth_sub = bluetooth.add_subparsers(dest="bluetooth_command")

    bluetooth_status = bluetooth_sub.add_parser("status", help="Show adapter/PAN status")
    _add_root_argument(bluetooth_status)
    bluetooth_status.set_defaults(handler=cmd_bluetooth_status)

    bluetooth_configure = bluetooth_sub.add_parser("configure", help="Set adapter name/discovery")
    _add_root_argument(bluetooth_configure)
    bluetooth_configure.set_defaults(handler=cmd_bluetooth_configure)

    bluetooth_network = bluetooth_sub.add_parser("network", help="Manage the Bluetooth PAN")
    network_sub = bluetooth_network.add_subparsers(dest="network_command")

    network_start = network_sub.add_parser("start", help="Create bridge, NAP server and DHCP")
    _add_root_argument(network_start)
    network_start.set_defaults(handler=cmd_bluetooth_network_start)

    network_stop = network_sub.add_parser("stop", help="Remove bridge, NAP server and DHCP")
    _add_root_argument(network_stop)
    network_stop.set_defaults(handler=cmd_bluetooth_network_stop)

    bluetooth_start = bluetooth_sub.add_parser("start", help="Start PAN and web UI (foreground)")
    bluetooth_start.add_argument("--no-web", action="store_true", help="start PAN only")
    bluetooth_start.add_argument("--host", default=None, help="web bind host override")
    bluetooth_start.add_argument("--port", type=int, default=None, help="web port override")
    _add_root_argument(bluetooth_start)
    bluetooth_start.set_defaults(handler=cmd_bluetooth_start)

    bluetooth_stop = bluetooth_sub.add_parser("stop", help="Stop PAN and web helper processes")
    _add_root_argument(bluetooth_stop)
    bluetooth_stop.set_defaults(handler=cmd_bluetooth_stop)

    bluetooth_web = bluetooth_sub.add_parser("web", help="Run only the management web UI")
    bluetooth_web.add_argument("--host", default=None, help="web bind host override")
    bluetooth_web.add_argument("--port", type=int, default=None, help="web port override")
    _add_root_argument(bluetooth_web)
    bluetooth_web.set_defaults(handler=cmd_bluetooth_web)

    bluetooth_trust = bluetooth_sub.add_parser(
        "trust", help="Trust a paired device on the Pi (BlueZ Trusted: yes)"
    )
    bluetooth_trust.add_argument("address", help="device MAC address (AA:BB:CC:DD:EE:FF)")
    _add_root_argument(bluetooth_trust)
    bluetooth_trust.set_defaults(handler=cmd_bluetooth_trust, trusted=True)

    bluetooth_untrust = bluetooth_sub.add_parser(
        "untrust", help="Remove Pi-side trust from a paired device"
    )
    bluetooth_untrust.add_argument("address", help="device MAC address (AA:BB:CC:DD:EE:FF)")
    _add_root_argument(bluetooth_untrust)
    bluetooth_untrust.set_defaults(handler=cmd_bluetooth_trust, trusted=False)

    wifi = sub.add_parser("wifi", help="Optional Wi-Fi AP fallback")
    wifi_sub = wifi.add_subparsers(dest="wifi_command")

    wifi_status = wifi_sub.add_parser("status", help="Show AP/bridge/DHCP status")
    _add_root_argument(wifi_status)
    wifi_status.set_defaults(handler=cmd_wifi_status)

    wifi_configure = wifi_sub.add_parser("configure", help="Generate or set the WPA2 passphrase")
    wifi_configure.add_argument("--psk", default=None, help="explicit 8-63 character passphrase")
    wifi_configure.add_argument(
        "--regenerate", action="store_true", help="replace the stored passphrase"
    )
    _add_root_argument(wifi_configure)
    wifi_configure.set_defaults(handler=cmd_wifi_configure)

    wifi_psk = wifi_sub.add_parser("psk", help="Print the stored WPA2 passphrase")
    _add_root_argument(wifi_psk)
    wifi_psk.set_defaults(handler=cmd_wifi_psk)

    wifi_start = wifi_sub.add_parser("start", help="Start the AP on its isolated bridge")
    _add_root_argument(wifi_start)
    wifi_start.set_defaults(handler=cmd_wifi_start)

    wifi_stop = wifi_sub.add_parser("stop", help="Stop the AP and remove its bridge")
    _add_root_argument(wifi_stop)
    wifi_stop.set_defaults(handler=cmd_wifi_stop)

    return parser


def _dispatch(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.version or args.command == "version":
        return cmd_version(args)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "boot":
        return cmd_boot(args)
    if args.command in {"gadget", "mode", "payload", "bluetooth", "wifi", "state", "update", "capabilities", "display"}:
        handler: Any = getattr(args, "handler", None)
        if handler is None:
            parser.parse_args([args.command, "--help"])
            return 0
        return handler(args)

    parser.print_help()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    result = _dispatch(parser, args)

    command = getattr(args, "command", None) or "version"
    subcommand = next(
        (
            getattr(args, name)
            for name in (
                "gadget_command",
                "mode_command",
                "payload_command",
                "bluetooth_command",
                "wifi_command",
            )
            if getattr(args, name, None)
        ),
        None,
    )
    label = " ".join(part for part in (command, subcommand) if part)
    root = Path(getattr(args, "root", DEFAULT_INSTALL_ROOT))
    record(root, "cli", command=label, result="ok" if result == 0 else "error")
    return result


if __name__ == "__main__":
    sys.exit(main())
