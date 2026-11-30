"""YAML mode definitions, discovery, and the ``modes/staged`` pointer.

A mode is a small YAML file describing a USB gadget plus the payloads that
should run once it is applied.  Payload execution itself arrives in Phase 3;
Phase 2 is responsible for parsing, validating, selecting and applying modes.

The mode selected for the next boot is called the **staged** mode and lives in
``modes/staged``.  The mode whose gadget is attached right now is the
**current** mode and is recorded by the orchestrator in
``state/current_mode``.  ``modes/active`` and ``state/applied_mode`` are read as
legacy fallbacks so older installs keep working.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

from ..gadget.errors import GadgetError
from ..gadget.manager import DEFAULT_GADGET_NAME, DEFAULT_INSTALL_ROOT, GadgetSpec
from ..requirements import RequirementError, normalize_requirements, requires_timeout
from .errors import InvalidMode, ModeNotFound

MODE_SUFFIXES = (".yaml", ".yml", ".conf")
STAGED_FILENAME = "staged"
LEGACY_ACTIVE_FILENAME = "active"
DEFAULT_MODE_NAME = "stealth"


@dataclass
class Mode:
    """A parsed, validated mode definition."""

    name: str
    usb: GadgetSpec
    description: str = ""
    payload: List[Dict[str, Any]] = field(default_factory=list)
    led: str = "none"
    on_finish: str = "none"
    source: Optional[Path] = None

    def summary(self) -> str:
        functions = ", ".join(request.name for request in self.usb.functions) or "(none)"
        lines = [
            f"  Name        : {self.name}",
            f"  Description : {self.description or '(none)'}",
            f"  USB         : {functions}",
            f"  Payloads    : {len(self.payload)}",
            f"  LED         : {self.led}",
            f"  On finish   : {self.on_finish}",
        ]
        if self.source is not None:
            lines.append(f"  Source      : {self.source}")
        return "\n".join(lines)


def _normalize_payload(raw: Any, mode_name: str) -> List[Dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise InvalidMode(f"mode {mode_name!r}: 'payload' must be a list")

    normalized: List[Dict[str, Any]] = []
    for index, item in enumerate(raw):
        if isinstance(item, str):
            # The type is inferred from the file extension when the payload runs.
            item = {"file": item}
        if not isinstance(item, dict):
            raise InvalidMode(f"mode {mode_name!r}: payload[{index}] must be a mapping or string")
        entry = dict(item)
        if not entry.get("file"):
            raise InvalidMode(f"mode {mode_name!r}: payload[{index}] needs a 'file'")
        try:
            entry["requires"] = normalize_requirements(entry.get("requires"))
            requires_timeout(entry)
        except RequirementError as exc:
            raise InvalidMode(f"mode {mode_name!r}: payload[{index}]: {exc}") from exc
        normalized.append(entry)
    return normalized


def load_mode(
    path: Union[str, Path],
    *,
    name: Optional[str] = None,
    install_root: Union[str, Path] = DEFAULT_INSTALL_ROOT,
) -> Mode:
    """Parse and validate a mode YAML file."""

    mode_path = Path(path)
    try:
        data = yaml.safe_load(mode_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ModeNotFound(f"mode file not found: {mode_path}") from exc
    except yaml.YAMLError as exc:
        raise InvalidMode(f"invalid YAML in {mode_path}: {exc}") from exc

    if data is None:
        raise InvalidMode(f"mode file is empty: {mode_path}")
    if not isinstance(data, dict):
        raise InvalidMode(f"mode file must contain a mapping: {mode_path}")

    mode_name = str(data.get("name") or name or mode_path.stem)
    if "usb" not in data:
        raise InvalidMode(f"mode {mode_name!r} has no 'usb' section")
    try:
        # Modes select the active configuration; the configfs gadget itself
        # is always named 'platypus' so switching modes tears down and
        # rebuilds one stable gadget rather than leaving stale ones behind.
        usb = GadgetSpec.from_mapping(
            data, name=DEFAULT_GADGET_NAME, install_root=install_root
        )
    except GadgetError as exc:
        raise InvalidMode(f"mode {mode_name!r}: {exc}") from exc

    return Mode(
        name=mode_name,
        usb=usb,
        description=str(data.get("description", "")),
        payload=_normalize_payload(data.get("payload"), mode_name),
        led=str(data.get("led", "none")),
        on_finish=str(data.get("on_finish", "none")),
        source=mode_path,
    )


def resolve_mode_path(name: str, modes_dir: Union[str, Path]) -> Path:
    """Resolve a mode name to a YAML file inside ``modes_dir``."""

    root = Path(modes_dir)
    candidate = Path(name)
    if candidate.suffix in MODE_SUFFIXES and candidate.is_file():
        return candidate

    for suffix in MODE_SUFFIXES:
        path = root / f"{name}{suffix}"
        if path.is_file():
            return path
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.stem == name and path.suffix in MODE_SUFFIXES:
            return path
    raise ModeNotFound(f"unknown mode {name!r} in {root}")


def load_mode_by_name(
    name: str,
    modes_dir: Union[str, Path],
    *,
    install_root: Union[str, Path] = DEFAULT_INSTALL_ROOT,
) -> Mode:
    return load_mode(resolve_mode_path(name, modes_dir), install_root=install_root)


def list_modes(
    modes_dir: Union[str, Path],
    *,
    install_root: Union[str, Path] = DEFAULT_INSTALL_ROOT,
) -> List[Mode]:
    """Return all loadable modes under ``modes_dir``, sorted by name."""

    root = Path(modes_dir)
    if not root.is_dir():
        return []
    modes: List[Mode] = []
    seen: set = set()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in MODE_SUFFIXES:
            continue
        try:
            mode = load_mode(path, install_root=install_root)
        except (InvalidMode, ModeNotFound):
            continue
        if mode.name in seen:
            continue
        seen.add(mode.name)
        modes.append(mode)
    return sorted(modes, key=lambda mode: mode.name)


def read_staged_mode(modes_dir: Union[str, Path]) -> Optional[str]:
    """Return the mode selected for the next boot.

    ``modes/staged`` is canonical.  If it is absent, ``modes/active`` is read
    so a device updated from an older Platypus release keeps its selection.
    """

    root = Path(modes_dir)
    for filename in (STAGED_FILENAME, LEGACY_ACTIVE_FILENAME):
        path = root / filename
        try:
            name = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if name:
            return name
    return None


def write_staged_mode(modes_dir: Union[str, Path], name: str) -> Path:
    """Persist the next-boot mode in ``modes/staged``.

    Any legacy ``modes/active`` file is removed so two pointers cannot
    disagree after a migration.
    """

    if not name or any(char in name for char in "\r\n"):
        raise InvalidMode("mode name must be a single non-empty line")
    root = Path(modes_dir)
    root.mkdir(parents=True, exist_ok=True)
    staged = root / STAGED_FILENAME
    staged.write_text(f"{name}\n", encoding="utf-8")
    try:
        (root / LEGACY_ACTIVE_FILENAME).unlink()
    except FileNotFoundError:
        pass
    return staged


def staged_mode_or_default(modes_dir: Union[str, Path]) -> Optional[str]:
    """Return the staged mode, falling back to the stealth default.

    The fallback only applies when the stealth mode actually exists, so a
    damaged install still produces a clear "unknown mode" error instead of
    silently pretending a mode was selected.
    """

    name = read_staged_mode(modes_dir)
    if name:
        return name
    try:
        resolve_mode_path(DEFAULT_MODE_NAME, modes_dir)
    except ModeNotFound:
        return None
    return DEFAULT_MODE_NAME


# Backwards-compatible names retained for callers written before the
# current/staged terminology was introduced.
read_active_mode = read_staged_mode
write_active_mode = write_staged_mode
