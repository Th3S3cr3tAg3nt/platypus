"""Dispatch and execute Python, Bash and DuckyScript payloads."""

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from .context import PayloadContext
from .ducky import DuckyInterpreter, HidKeyboard
from .errors import PayloadError, PayloadFailed, PayloadNotFound, UnsupportedPayload

PathLike = Union[str, Path]
Payload = Union[str, Dict[str, Any]]

PAYLOAD_SUFFIXES = (".txt", ".duck", ".ducky", ".py", ".sh", ".bash")

TYPE_ALIASES: Dict[str, str] = {
    "ducky": "ducky",
    "duckyscript": "ducky",
    "txt": "ducky",
    "py": "python",
    "python": "python",
    "sh": "bash",
    "bash": "bash",
    "shell": "bash",
}


def infer_payload_type(filename: PathLike) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    return TYPE_ALIASES.get(suffix, "ducky")


def normalize_payload(payload: Payload) -> Dict[str, Any]:
    if isinstance(payload, str):
        return {"type": infer_payload_type(payload), "file": payload}
    if not isinstance(payload, dict):
        raise PayloadError(f"payload entry must be a string or mapping, got {type(payload)}")
    entry = dict(payload)
    filename = entry.get("file") or entry.get("path")
    if not filename:
        raise PayloadError("payload entry needs a 'file'")
    entry["file"] = filename
    raw_type = str(entry.get("type") or infer_payload_type(filename)).lower()
    entry["type"] = TYPE_ALIASES.get(raw_type, raw_type)
    return entry


@dataclass
class PayloadResult:
    type: str
    file: str
    ok: bool
    output: str = ""
    error: str = ""
    actions: List[str] = field(default_factory=list)

    def render(self) -> str:
        status = "OK" if self.ok else "FAILED"
        lines = [f"  [{status}] {self.type}: {self.file}"]
        for action in self.actions:
            lines.append(f"    - {action}")
        if self.output:
            for line in self.output.rstrip().splitlines():
                lines.append(f"    | {line}")
        if self.error:
            lines.append(f"    ! {self.error}")
        return "\n".join(lines)


class PayloadRunner:
    """Run payload entries sequentially against a shared context."""

    def __init__(
        self,
        context: PayloadContext,
        *,
        subprocess_run: Optional[Callable[..., Any]] = None,
        keyboard_factory: Optional[Callable[[str], HidKeyboard]] = None,
    ) -> None:
        self.context = context
        self._subprocess_run = subprocess_run or subprocess.run
        self._keyboard_factory = keyboard_factory

    def run_all(self, payloads: List[Payload]) -> List[PayloadResult]:
        return [self.run_one(payload) for payload in payloads or []]

    def run_one(self, payload: Payload) -> PayloadResult:
        entry: Dict[str, Any] = {}
        payload_type = "unknown"
        filename = "<unknown>"
        try:
            entry = normalize_payload(payload)
            payload_type = entry["type"]
            filename = str(entry["file"])
            path = self._resolve(filename)
            if not path.is_file():
                raise PayloadNotFound(f"payload file does not exist: {path}")

            if payload_type == "ducky":
                actions = self._run_ducky(path, entry)
                return PayloadResult(payload_type, filename, True, actions=actions)

            if payload_type in {"python", "bash"}:
                output = self._run_process(path, entry)
                return PayloadResult(payload_type, filename, True, output=output)

            raise UnsupportedPayload(f"unsupported payload type: {payload_type!r}")
        except PayloadError as exc:
            return PayloadResult(payload_type, filename, False, error=str(exc))
        except Exception as exc:  # keep one bad payload from aborting the rest
            return PayloadResult(
                payload_type, filename, False, error=f"{type(exc).__name__}: {exc}"
            )

    def run_nested(self, payload_type: str, filename: str) -> PayloadResult:
        result = self.run_one({"type": payload_type, "file": filename})
        if not result.ok:
            raise PayloadFailed(f"nested {payload_type} payload failed: {result.error}")
        return result

    def _resolve(self, filename: str) -> Path:
        path = Path(filename).expanduser()
        if not path.is_absolute():
            path = self.context.install_root / path
        return path.resolve()

    def _run_process(self, path: Path, entry: Dict[str, Any]) -> str:
        args = [str(item) for item in (entry.get("args") or [])]
        command = ([sys.executable] if entry["type"] == "python" else ["bash"]) + [str(path)] + args
        env = self.context.environment()
        for key, value in (entry.get("env") or {}).items():
            env[str(key)] = str(value)
        completed = self._subprocess_run(
            command,
            cwd=str(self.context.install_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=float(entry.get("timeout", 300)),
            check=False,
        )
        output = "\n".join(
            part for part in (getattr(completed, "stdout", ""), getattr(completed, "stderr", "")) if part
        )
        if getattr(completed, "returncode", 0) != 0:
            raise PayloadFailed(
                f"{entry['type']} payload exited with {completed.returncode}: {output.strip()}"
            )
        return output

    def _run_ducky(self, path: Path, entry: Dict[str, Any]) -> List[str]:
        device = str(entry.get("device", "/dev/hidg0"))
        if self._keyboard_factory is not None:
            keyboard = self._keyboard_factory(device)
        else:
            keyboard = HidKeyboard(
                device_path=device,
                sleep_fn=self.context.sleep_fn,
            )
        keyboard.default_delay_ms = int(entry.get("default_delay", 0))
        try:
            interpreter = DuckyInterpreter(keyboard=keyboard, sleep_fn=self.context.sleep_fn)
            return interpreter.execute_file(
                path, context=self.context, nested_runner=self.run_nested
            )
        finally:
            keyboard.close()
