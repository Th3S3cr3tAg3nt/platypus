import subprocess
import sys
from pathlib import Path

from platypus.payloads.context import PayloadContext
from platypus.payloads.runners import PayloadRunner, infer_payload_type, normalize_payload


class RecordingKeyboard:
    def __init__(self):
        self.events = []
        self.default_delay_ms = 0

    def press(self, keys, modifiers=0):
        self.events.append(("press", list(keys), modifiers))

    def tap(self, key, modifiers=0):
        self.press([key], modifiers)

    def type_text(self, text):
        self.events.append(("type", text))

    def close(self):
        pass


def make_root(tmp_path: Path) -> Path:
    (tmp_path / "payloads" / "python").mkdir(parents=True)
    (tmp_path / "payloads" / "bash").mkdir(parents=True)
    (tmp_path / "payloads" / "ducky").mkdir(parents=True)
    return tmp_path


def test_type_inference_and_normalization(tmp_path: Path):
    assert infer_payload_type("a.txt") == "ducky"
    assert infer_payload_type("a.py") == "python"
    assert infer_payload_type("a.sh") == "bash"
    assert normalize_payload("a.py") == {"type": "python", "file": "a.py"}
    assert normalize_payload({"file": "a.sh", "type": "shell"})["type"] == "bash"


def test_python_runner_uses_context_environment(monkeypatch, tmp_path: Path):
    root = make_root(tmp_path)
    script = root / "payloads" / "python" / "hello.py"
    script.write_text("print('hi')\n", encoding="utf-8")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setattr("platypus.payloads.runners.subprocess.run", fake_run)
    context = PayloadContext(root, mode_name="demo", sleep_fn=lambda _seconds: None)

    result = PayloadRunner(context).run_one({"type": "python", "file": "payloads/python/hello.py"})

    assert result.ok and result.output == "ok"
    command, kwargs = calls[0]
    assert command[0] == sys.executable
    assert command[1] == str(script)
    assert kwargs["cwd"] == str(root)
    assert kwargs["env"]["PLATYPUS_MODE"] == "demo"
    assert str(root) in kwargs["env"]["PYTHONPATH"]


def test_bash_runner_reports_failure(monkeypatch, tmp_path: Path):
    root = make_root(tmp_path)
    script = root / "payloads" / "bash" / "bad.sh"
    script.write_text("exit 2\n", encoding="utf-8")

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 2, stdout="", stderr="bad thing")

    monkeypatch.setattr("platypus.payloads.runners.subprocess.run", fake_run)
    runner = PayloadRunner(PayloadContext(root, sleep_fn=lambda _seconds: None))

    result = runner.run_one({"type": "bash", "file": "payloads/bash/bad.sh"})

    assert not result.ok
    assert "bad thing" in result.error


def test_ducky_runner_uses_injected_keyboard(tmp_path: Path):
    root = make_root(tmp_path)
    script = root / "payloads" / "ducky" / "script.txt"
    script.write_text("LED green\nSTRING Hi\n", encoding="utf-8")
    keyboard = RecordingKeyboard()
    context = PayloadContext(root, mode_name="demo", sleep_fn=lambda _seconds: None)
    runner = PayloadRunner(context, keyboard_factory=lambda _device: keyboard)

    result = runner.run_one({"type": "ducky", "file": "payloads/ducky/script.txt"})

    assert result.ok
    assert any(action.startswith("LED set to green") for action in result.actions)
    assert ("type", "Hi") in keyboard.events
    assert (root / "state" / "led").read_text().strip() == "green"


def test_run_all_continues_after_failure(monkeypatch, tmp_path: Path):
    root = make_root(tmp_path)
    script = root / "payloads" / "python" / "hello.py"
    script.write_text("print('hi')\n", encoding="utf-8")
    monkeypatch.setattr(
        "platypus.payloads.runners.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, stdout="ok"),
    )
    runner = PayloadRunner(PayloadContext(root, sleep_fn=lambda _seconds: None))

    results = runner.run_all(
        [{"type": "ducky", "file": "missing.txt"}, "payloads/python/hello.py"]
    )

    assert len(results) == 2
    assert not results[0].ok
    assert results[1].ok
