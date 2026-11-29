import shutil
import subprocess
from pathlib import Path

import pytest

from platypus.payloads import parse_script, validate_script

ROOT = Path(__file__).resolve().parents[1]
DUCKY_DIR = ROOT / "payloads" / "ducky"
PYTHON_DIR = ROOT / "payloads" / "python"
BASH_DIR = ROOT / "payloads" / "bash"
SAFE_DUCKY_EXAMPLES = ("led_signal.txt", "loot_demo.txt")


@pytest.mark.parametrize("script", sorted(DUCKY_DIR.glob("*.txt")), ids=lambda p: p.name)
def test_ducky_examples_validate(script: Path):
    validate_script(script.read_text(encoding="utf-8"))


@pytest.mark.parametrize("script", sorted(PYTHON_DIR.glob("*.py")), ids=lambda p: p.name)
def test_python_examples_compile(script: Path):
    compile(script.read_text(encoding="utf-8"), str(script), "exec")


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is unavailable")
@pytest.mark.parametrize("script", sorted(BASH_DIR.glob("*.sh")), ids=lambda p: p.name)
def test_bash_examples_pass_syntax_check(script: Path):
    result = subprocess.run(
        ["bash", "-n", str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("filename", SAFE_DUCKY_EXAMPLES)
def test_safe_ducky_examples_avoid_string_keystrokes(filename: str):
    text = (DUCKY_DIR / filename).read_text(encoding="utf-8")
    assert not [
        command
        for command in parse_script(text)
        if command.name in {"STRING", "STRINGLN", "TYPE"}
    ]


def test_rickroll_is_validated_hid_demo_not_safe_example():
    text = (DUCKY_DIR / "rickroll.txt").read_text(encoding="utf-8")
    commands = parse_script(text)
    names = {command.name for command in commands}

    validate_script(text)
    assert {"GUI", "STRING", "ENTER"} <= names
    assert "rickroll.txt" not in SAFE_DUCKY_EXAMPLES
