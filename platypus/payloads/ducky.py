"""Pure-Python DuckyScript parser and interpreter.

Standard statements write 8-byte boot-keyboard reports to ``/dev/hidg0``.
Platypus extensions (``LED``, ``SWITCH_MODE``, ``WAIT_FOR_IP``, ``LOOT``,
``RUN_PYTHON`` and ``RUN_BASH``) dispatch through the payload context and an
optional nested payload runner.
"""

import os
import stat
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from .errors import DuckySyntaxError, PayloadError

PathLike = Union[str, Path]

MODIFIER_BITS: Dict[str, int] = {
    "CTRL": 0x01,
    "CONTROL": 0x01,
    "SHIFT": 0x02,
    "ALT": 0x04,
    "GUI": 0x08,
    "WIN": 0x08,
    "WINDOWS": 0x08,
    "COMMAND": 0x08,
}

KEY_NAMES: Dict[str, int] = {
    "ENTER": 0x28,
    "RETURN": 0x28,
    "ESC": 0x29,
    "ESCAPE": 0x29,
    "BACKSPACE": 0x2A,
    "TAB": 0x2B,
    "SPACE": 0x2C,
    "CAPSLOCK": 0x39,
    "INSERT": 0x49,
    "HOME": 0x4A,
    "PAGEUP": 0x4B,
    "DELETE": 0x4C,
    "DEL": 0x4C,
    "END": 0x4D,
    "PAGEDOWN": 0x4E,
    "RIGHT": 0x4F,
    "LEFT": 0x50,
    "DOWN": 0x51,
    "UP": 0x52,
}
for _index in range(1, 13):
    KEY_NAMES[f"F{_index}"] = 0x39 + _index

_ASCII_KEYS: Dict[str, int] = {}
for _offset, _letter in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _ASCII_KEYS[_letter] = 0x04 + _offset
    _ASCII_KEYS[_letter.upper()] = 0x04 + _offset
for _offset, _digit in enumerate("1234567890"):
    _ASCII_KEYS[_digit] = 0x1E + _offset

_SYMBOLS: Dict[str, tuple] = {
    " ": (0x2C, False),
    "-": (0x2D, False),
    "=": (0x2E, False),
    "[": (0x2F, False),
    "]": (0x30, False),
    "\\": (0x31, False),
    ";": (0x33, False),
    "'": (0x34, False),
    "`": (0x35, False),
    ",": (0x36, False),
    ".": (0x37, False),
    "/": (0x38, False),
    "!": (0x1E, True),
    "@": (0x1F, True),
    "#": (0x20, True),
    "$": (0x21, True),
    "%": (0x22, True),
    "^": (0x23, True),
    "&": (0x24, True),
    "*": (0x25, True),
    "(": (0x26, True),
    ")": (0x27, True),
    "_": (0x2D, True),
    "+": (0x2E, True),
    "{": (0x2F, True),
    "}": (0x30, True),
    "|": (0x31, True),
    ":": (0x33, True),
    '"': (0x34, True),
    "~": (0x35, True),
    "<": (0x36, True),
    ">": (0x37, True),
    "?": (0x38, True),
    "\n": (0x28, False),
    "\t": (0x2B, False),
}

REST_COMMANDS = frozenset({"STRING", "STRINGLN", "TYPE", "LED", "SWITCH_MODE", "RUN_PYTHON", "RUN_BASH"})
SHIFT_BIT = 0x02
REPORT_LENGTH = 8


def key_code(token: str) -> int:
    """Resolve one DuckyScript token to a HID usage ID."""

    upper = token.strip().upper()
    if upper in KEY_NAMES:
        return KEY_NAMES[upper]
    if len(token) == 1:
        if token in _ASCII_KEYS:
            return _ASCII_KEYS[token]
        if token in _SYMBOLS:
            return _SYMBOLS[token][0]
    raise DuckySyntaxError(f"unknown key: {token!r}")


def char_report(char: str) -> tuple:
    """Return ``(keycode, shifted)`` for one printable character."""

    if char in _SYMBOLS:
        return _SYMBOLS[char]
    if char in _ASCII_KEYS:
        return _ASCII_KEYS[char], char.isupper()
    raise DuckySyntaxError(f"cannot type character: {char!r}")


@dataclass
class DuckyCommand:
    name: str
    args: List[str]
    raw: str
    line: int


@dataclass
class HidKeyboard:
    """Translate keystrokes into 8-byte HID reports.

    ``writer_factory`` is injectable so tests can use an in-memory stream.  The
    real device is opened lazily, which means scripts with no HID statements
    still work on modes that do not expose a keyboard.
    """

    device_path: str = "/dev/hidg0"
    writer_factory: Optional[Callable[[], Any]] = None
    sleep_fn: Callable[[float], None] = time.sleep
    default_delay_ms: int = 0
    _writer: Optional[Any] = field(default=None, init=False, repr=False)

    def _get_writer(self) -> Any:
        if self._writer is None:
            if self.writer_factory is not None:
                self._writer = self.writer_factory()
            else:
                # O_WRONLY (never O_CREAT): a missing node must fail loudly.
                # Historically ``open(path, 'wb')`` silently created a regular
                # file at /dev/hidg0 and keystrokes vanished into it.
                try:
                    fd = os.open(self.device_path, os.O_WRONLY)
                except OSError as exc:
                    raise PayloadError(
                        f"HID device {self.device_path} is unavailable: {exc}. "
                        "Apply a mode with a 'hid' function (e.g. "
                        "`platypus mode apply hid_only`) before running an HID payload."
                    ) from exc
                try:
                    if not stat.S_ISCHR(os.fstat(fd).st_mode):
                        raise PayloadError(
                            f"{self.device_path} is not a character device; "
                            "refusing to write HID reports to a regular file"
                        )
                    self._writer = os.fdopen(fd, "wb", buffering=0)
                except Exception:
                    os.close(fd)
                    raise
        return self._writer

    def write_report(self, report: Sequence[int]) -> None:
        data = bytes(list(report)[:REPORT_LENGTH]).ljust(REPORT_LENGTH, b"\0")
        self._get_writer().write(data)

    def press(self, keys: Sequence[int], modifiers: int = 0) -> None:
        report = [0] * REPORT_LENGTH
        report[0] = int(modifiers) & 0xFF
        for index, key in enumerate(list(keys)[:6]):
            report[2 + index] = int(key) & 0xFF
        self.write_report(report)
        self.write_report([0] * REPORT_LENGTH)
        if self.default_delay_ms:
            self.sleep_fn(self.default_delay_ms / 1000.0)

    def tap(self, key: int, modifiers: int = 0) -> None:
        self.press([key], modifiers)

    def type_char(self, char: str) -> None:
        code, shifted = char_report(char)
        self.press([code], SHIFT_BIT if shifted else 0)

    def type_text(self, text: str) -> None:
        for char in text:
            self.type_char(char)

    def close(self) -> None:
        if self._writer is not None:
            close = getattr(self._writer, "close", None)
            if close is not None:
                close()
            self._writer = None

    def __enter__(self) -> "HidKeyboard":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


def parse_script(text: str) -> List[DuckyCommand]:
    """Parse DuckyScript text into executable commands."""

    commands: List[DuckyCommand] = []
    for line_number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if upper == "REM" or upper.startswith("REM ") or upper.startswith("REM\t"):
            continue

        parts = stripped.split(None, 1)
        name = parts[0].upper()
        rest = parts[1] if len(parts) > 1 else ""
        args = [rest] if name in REST_COMMANDS else (rest.split() if rest else [])
        commands.append(DuckyCommand(name, args, stripped, line_number))
    return commands


@dataclass
class DuckyInterpreter:
    """Execute parsed DuckyScript commands."""

    keyboard: Optional[HidKeyboard] = None
    sleep_fn: Callable[[float], None] = time.sleep

    def execute_file(
        self,
        path: PathLike,
        context: Any = None,
        nested_runner: Optional[Callable[[str, str], Any]] = None,
    ) -> List[str]:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise PayloadError(f"DuckyScript not found: {path}") from exc
        return self.execute(parse_script(text), context=context, nested_runner=nested_runner)

    def execute(
        self,
        commands: Sequence[DuckyCommand],
        context: Any = None,
        nested_runner: Optional[Callable[[str, str], Any]] = None,
    ) -> List[str]:
        keyboard = self.keyboard or HidKeyboard(sleep_fn=self.sleep_fn)
        actions: List[str] = []
        last: Optional[DuckyCommand] = None

        for command in commands:
            if command.name in {"DEFAULT_DELAY", "DEFAULTDELAY"}:
                keyboard.default_delay_ms = _positive_int(command, 0)
                last = command
                continue
            if command.name == "REPEAT":
                count = _positive_int(command, 0)
                if last is None:
                    raise DuckySyntaxError(f"line {command.line}: REPEAT has no previous command")
                for _ in range(count):
                    actions.extend(self._execute_one(last, context, keyboard, nested_runner))
                continue
            actions.extend(self._execute_one(command, context, keyboard, nested_runner))
            last = command
        return actions

    def _execute_one(
        self,
        command: DuckyCommand,
        context: Any,
        keyboard: HidKeyboard,
        nested_runner: Optional[Callable[[str, str], Any]],
    ) -> List[str]:
        name = command.name
        args = command.args

        if name in {"STRING", "TYPE"}:
            keyboard.type_text(args[0] if args else "")
            return []
        if name == "STRINGLN":
            keyboard.type_text(args[0] if args else "")
            keyboard.tap(KEY_NAMES["ENTER"])
            return []
        if name in {"DELAY", "PAUSE"}:
            self.sleep_fn(_positive_int(command, 0) / 1000.0)
            return []
        if name in {"ENTER", "RETURN", "ESC", "ESCAPE", "BACKSPACE", "TAB", "SPACE"} or name in KEY_NAMES:
            keyboard.tap(key_code(name))
            return []
        if name in MODIFIER_BITS:
            modifiers = MODIFIER_BITS[name]
            keys: List[int] = []
            for token in args:
                token_upper = token.upper()
                if token_upper in MODIFIER_BITS:
                    modifiers |= MODIFIER_BITS[token_upper]
                else:
                    keys.append(key_code(token))
            if not keys:
                raise DuckySyntaxError(f"line {command.line}: {name} needs a key")
            keyboard.press(keys, modifiers)
            return []

        actions: List[str] = []
        if name == "LED":
            _require_context(command, context)
            state = " ".join(args)
            context.set_led(state)
            actions.append(f"LED set to {state}")
            return actions
        if name == "SWITCH_MODE":
            _require_context(command, context)
            target = " ".join(args)
            context.switch_mode(target)
            actions.append(f"switched active mode to {target}")
            return actions
        if name == "WAIT_FOR_IP":
            _require_context(command, context)
            interface = args[0] if args else None
            timeout = float(args[1]) if len(args) > 1 else 30.0
            if not context.wait_for_ip(interface, timeout=timeout):
                raise PayloadError(f"line {command.line}: no IP address appeared")
            actions.append(f"IP ready on {interface or 'any interface'}")
            return actions
        if name == "LOOT":
            _require_context(command, context)
            if len(args) < 2:
                raise DuckySyntaxError(f"line {command.line}: LOOT needs a name and content")
            target = context.write_loot(args[0], " ".join(args[1:]))
            actions.append(f"loot written to {target}")
            return actions
        if name in {"RUN_PYTHON", "RUN_BASH"}:
            if nested_runner is None:
                raise PayloadError(f"line {command.line}: {name} has no runner")
            payload_type = "python" if name == "RUN_PYTHON" else "bash"
            result = nested_runner(payload_type, " ".join(args))
            actions.append(f"{payload_type} payload completed: {getattr(result, 'file', args)}")
            return actions

        raise DuckySyntaxError(f"line {command.line}: unknown command {name!r}")


def _positive_int(command: DuckyCommand, default: int) -> int:
    if not command.args:
        return default
    try:
        value = int(command.args[0], 0)
    except ValueError as exc:
        raise DuckySyntaxError(f"line {command.line}: expected an integer, got {command.args[0]!r}") from exc
    if value < 0:
        raise DuckySyntaxError(f"line {command.line}: value must not be negative")
    return value


def _require_context(command: DuckyCommand, context: Any) -> None:
    if context is None:
        raise PayloadError(f"line {command.line}: extension {command.name!r} needs a payload context")


def validate_script(text: str) -> List[DuckyCommand]:
    """Parse and validate commands without opening a HID device.

    This is intentionally stricter than :func:`parse_script`: unknown commands,
    malformed numeric arguments and unknown keys are reported with line
    numbers so ``platypus payload validate`` and the web editor can catch typos
    safely.
    """

    commands = parse_script(text)
    for command in commands:
        name = command.name
        args = command.args
        if name in {"DEFAULT_DELAY", "DEFAULTDELAY", "DELAY", "PAUSE", "REPEAT"}:
            _positive_int(command, 0)
        elif name in {"STRING", "TYPE", "STRINGLN", "LED", "SWITCH_MODE", "RUN_PYTHON", "RUN_BASH"}:
            continue
        elif name == "WAIT_FOR_IP":
            if len(args) > 1:
                try:
                    float(args[1])
                except ValueError as exc:
                    raise DuckySyntaxError(
                        f"line {command.line}: expected a timeout, got {args[1]!r}"
                    ) from exc
        elif name == "LOOT":
            if len(args) < 2:
                raise DuckySyntaxError(f"line {command.line}: LOOT needs a name and content")
        elif name in MODIFIER_BITS:
            if not args:
                raise DuckySyntaxError(f"line {command.line}: {name} needs a key")
            for token in args:
                if token.upper() not in MODIFIER_BITS:
                    key_code(token)
        elif name in KEY_NAMES:
            continue
        else:
            raise DuckySyntaxError(f"line {command.line}: unknown command {name!r}")
    return commands
