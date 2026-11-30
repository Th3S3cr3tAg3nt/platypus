from pathlib import Path

import pytest

from platypus.payloads.ducky import (
    MODIFIER_BITS,
    DuckyInterpreter,
    HidKeyboard,
    char_report,
    key_code,
    parse_script,
    validate_script,
)
from platypus.payloads.errors import DuckySyntaxError, PayloadError


class FakeStream:
    def __init__(self):
        self.reports = []

    def write(self, data):
        self.reports.append(bytes(data))

    def close(self):
        pass


class FakeContext:
    def __init__(self):
        self.led = None
        self.switches = []
        self.loot = {}
        self.waits = []
        self.ip_ready = True

    def set_led(self, state):
        self.led = state

    def switch_mode(self, name):
        self.switches.append(name)

    def write_loot(self, name, data):
        self.loot[name] = data
        return Path("/tmp/loot") / name

    def wait_for_ip(self, interface=None, timeout=30, interval=1):
        self.waits.append((interface, timeout))
        return self.ip_ready


def keyboard_and_stream(**kwargs):
    stream = FakeStream()
    keyboard = HidKeyboard(writer_factory=lambda: stream, **kwargs)
    return keyboard, stream


def test_hid_keyboard_missing_device_fails_without_creating_file(tmp_path: Path):
    missing = tmp_path / "hidg0"
    keyboard = HidKeyboard(device_path=str(missing))

    with pytest.raises(PayloadError, match="HID device .* is unavailable"):
        keyboard.tap(0x28)

    assert not missing.exists()


def test_hid_keyboard_rejects_regular_file(tmp_path: Path):
    fake = tmp_path / "hidg0"
    fake.write_bytes(b"")
    keyboard = HidKeyboard(device_path=str(fake))

    with pytest.raises(PayloadError, match="not a character device"):
        keyboard.tap(0x28)

    assert fake.read_bytes() == b""


def test_parse_script_ignores_comments_and_preserves_string_spacing():
    commands = parse_script(
        "REM a comment\n\nSTRING Hello  world\nCTRL ALT DEL\nDELAY 10\n"
    )
    assert [command.name for command in commands] == ["STRING", "CTRL", "DELAY"]
    assert commands[0].args == ["Hello  world"]
    assert commands[1].args == ["ALT", "DEL"]
    assert commands[2].line == 5


def test_validate_script_rejects_unknown_commands_and_bad_delays():
    assert len(validate_script("REM ok\nSTRING hello\nDELAY 20\n")) == 2

    with pytest.raises(DuckySyntaxError, match="unknown command"):
        validate_script("NOT_A_COMMAND foo\n")
    with pytest.raises(DuckySyntaxError, match="expected an integer"):
        validate_script("DELAY nope\n")


def test_char_report_and_key_code_mappings():
    assert char_report("A") == (0x04, True)
    assert char_report("a") == (0x04, False)
    assert char_report("1") == (0x1E, False)
    assert key_code("ENTER") == 0x28
    assert key_code("F1") == 0x3A
    with pytest.raises(DuckySyntaxError):
        key_code("NOPE")


def test_keyboard_writes_eight_byte_reports():
    keyboard, stream = keyboard_and_stream()
    keyboard.type_text("A")
    assert stream.reports[0] == bytes([0x02, 0, 0x04, 0, 0, 0, 0, 0])
    assert stream.reports[1] == bytes(8)


def test_interpreter_handles_modifiers_and_special_keys():
    keyboard, stream = keyboard_and_stream()
    interpreter = DuckyInterpreter(keyboard=keyboard, sleep_fn=lambda _seconds: None)

    interpreter.execute(parse_script("GUI r\nENTER\n"))

    assert stream.reports[0] == bytes([0x08, 0, 0x15, 0, 0, 0, 0, 0])
    assert stream.reports[2] == bytes([0, 0, 0x28, 0, 0, 0, 0, 0])


def test_interpreter_repeats_previous_command_and_honours_delay():
    keyboard, stream = keyboard_and_stream()
    sleeps = []
    interpreter = DuckyInterpreter(keyboard=keyboard, sleep_fn=sleeps.append)

    interpreter.execute(parse_script("DELAY 20\nENTER\nREPEAT 2\n"))

    assert sleeps == [0.02]
    # One original ENTER plus two repeats; each press has a release report.
    assert len(stream.reports) == 6


def test_interpreter_extensions_use_context():
    keyboard, _stream = keyboard_and_stream()
    context = FakeContext()
    interpreter = DuckyInterpreter(keyboard=keyboard, sleep_fn=lambda _seconds: None)

    actions = interpreter.execute(
        parse_script(
            "LED blink_green\nSWITCH_MODE arming\nWAIT_FOR_IP usb0 5\nLOOT note hello world\n"
        ),
        context=context,
    )

    assert context.led == "blink_green"
    assert context.switches == ["arming"]
    assert context.waits == [("usb0", 5.0)]
    assert context.loot == {"note": "hello world"}
    assert len(actions) == 4

    context.ip_ready = False
    with pytest.raises(PayloadError, match="no IP address"):
        interpreter.execute(parse_script("WAIT_FOR_IP"), context=context)


def test_run_python_extension_calls_nested_runner():
    keyboard, _stream = keyboard_and_stream()
    calls = []
    interpreter = DuckyInterpreter(keyboard=keyboard, sleep_fn=lambda _seconds: None)

    interpreter.execute(
        parse_script("RUN_PYTHON payloads/python/hello.py"),
        nested_runner=lambda kind, filename: calls.append((kind, filename)) or filename,
    )

    assert calls == [("python", "payloads/python/hello.py")]
