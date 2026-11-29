"""Declarative external modules from ``deps.yaml``.

Modules can be checked out at a pinned ref and either copied into an install
subtree (``type: content``) or installed into the active virtual environment
(``pip: true``).  All external commands are injectable so update plans can be
tested without network access.
"""

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Union

import yaml

CommandRunner = Callable[[Sequence[str]], Any]


class DependencyError(Exception):
    """Raised when ``deps.yaml`` is invalid or an update step fails."""


def safe_name(value: str) -> str:
    """Return a single safe path component for a module name."""

    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value)).strip("-.")
    return cleaned or "module"


def _default_runner(argv: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


@dataclass
class Dependency:
    """One enabled or disabled entry from ``deps.yaml``."""

    name: str
    repo: str
    ref: str = "main"
    path: str = ""
    type: str = "content"
    pip: bool = False
    enabled: bool = True

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], index: int) -> "Dependency":
        if not isinstance(data, Mapping):
            raise DependencyError(f"modules[{index}] must be a mapping")
        name = str(data.get("name") or f"module-{index + 1}").strip()
        repo = str(data.get("repo") or "").strip()
        enabled = bool(data.get("enabled", True))
        if enabled and not repo:
            raise DependencyError(f"module {name!r} has no repo")
        pip = bool(data.get("pip", False))
        kind = str(data.get("type") or ("python" if pip else "content")).lower()
        if kind not in {"content", "python", "pip"}:
            raise DependencyError(f"module {name!r} has unknown type {kind!r}")
        return cls(
            name=name,
            repo=repo,
            ref=str(data.get("ref") or "main").strip() or "main",
            path=str(data.get("path") or "").strip(),
            type=kind,
            pip=pip or kind == "pip",
            enabled=enabled,
        )


@dataclass
class UpdateStep:
    """A human-readable step in an update plan or result."""

    module: str
    action: str
    detail: str

    def render(self) -> str:
        return f"  {self.action:9} {self.module:20} {self.detail}"


@dataclass
class UpdateResult:
    """Outcome of an update run."""

    steps: List[UpdateStep] = field(default_factory=list)
    failures: List[str] = field(default_factory=list)
    dry_run: bool = False

    @property
    def ok(self) -> bool:
        return not self.failures

    def render(self) -> str:
        header = "Update plan (dry run):" if self.dry_run else "Update result:"
        lines = [header]
        lines.extend(step.render() for step in self.steps)
        if self.failures:
            lines.append("Failures:")
            lines.extend(f"  - {failure}" for failure in self.failures)
        elif not self.dry_run:
            lines.append("All enabled modules updated.")
        return "\n".join(lines)


class DependencyManager:
    """Load, plan and apply external module updates."""

    def __init__(
        self,
        root: Union[str, Path],
        *,
        runner: Optional[CommandRunner] = None,
        deps_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.root = Path(root)
        self.deps_path = Path(deps_path) if deps_path is not None else self.root / "deps.yaml"
        self.cache_root = self.root / "third_party"
        self.runner = runner or _default_runner

    # -- helpers --------------------------------------------------------
    def _run(self, argv: Sequence[str], *, check: bool = True) -> Any:
        command = list(argv)
        try:
            result = self.runner(command)
        except (OSError, subprocess.SubprocessError) as exc:
            if check:
                raise DependencyError(f"command failed ({' '.join(command)}): {exc}") from exc
            return subprocess.CompletedProcess(command, 127, "", str(exc))
        if result is None:
            if check:
                raise DependencyError(f"no result from {' '.join(command)}")
            return subprocess.CompletedProcess(command, 127, "", "no result")
        if check and getattr(result, "returncode", 127) != 0:
            error = str(getattr(result, "stderr", "") or "").strip()
            raise DependencyError(
                f"command failed ({' '.join(command)}): {error or 'exit ' + str(result.returncode)}"
            )
        return result

    def cache_dir(self, dep: Dependency) -> Path:
        return self.cache_root / safe_name(dep.name)

    def target_path(self, dep: Dependency) -> Path:
        path = Path(dep.path or safe_name(dep.name)).expanduser()
        target = (path if path.is_absolute() else self.root / path).resolve()
        root = self.root.resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise DependencyError(f"module {dep.name!r} target escapes install root") from exc
        return target

    # -- loading --------------------------------------------------------
    def load(self) -> List[Dependency]:
        if not self.deps_path.is_file():
            return []
        try:
            raw = self.deps_path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw)
        except (OSError, yaml.YAMLError) as exc:
            raise DependencyError(f"could not read {self.deps_path}: {exc}") from exc
        if data is None:
            return []
        if not isinstance(data, Mapping):
            raise DependencyError(f"{self.deps_path} must contain a mapping")
        modules = data.get("modules") or []
        if not isinstance(modules, list):
            raise DependencyError("modules must be a list")
        return [Dependency.from_mapping(item, index) for index, item in enumerate(modules)]

    # -- planning and status -------------------------------------------
    def plan(self, deps: Sequence[Dependency]) -> List[UpdateStep]:
        steps: List[UpdateStep] = []
        for dep in deps:
            if not dep.enabled:
                steps.append(UpdateStep(dep.name, "skip", "disabled in deps.yaml"))
            elif dep.pip:
                steps.append(
                    UpdateStep(dep.name, "install", f"pip package from {dep.repo}@{dep.ref}")
                )
            else:
                steps.append(
                    UpdateStep(
                        dep.name,
                        "fetch",
                        f"{dep.repo}@{dep.ref} -> {self.cache_dir(dep)} -> {self.target_path(dep)}",
                    )
                )
        return steps

    def status(self) -> str:
        lines = ["External modules:"]
        deps = self.load()
        if not deps:
            lines.append("  (none declared)")
        for dep in deps:
            cache = self.cache_dir(dep)
            if not dep.enabled:
                lines.append(f"  {dep.name:20} disabled")
                continue
            head = self._run(
                ["git", "-C", str(cache), "rev-parse", "--short", "HEAD"],
                check=False,
            )
            state = (
                str(getattr(head, "stdout", "")).strip()
                if getattr(head, "returncode", 127) == 0
                else "not installed"
            )
            lines.append(f"  {dep.name:20} {dep.ref:10} {state} -> {cache}")
        return "\n".join(lines)

    # -- applying -------------------------------------------------------
    def _clone(self, dep: Dependency, cache: Path) -> None:
        if (cache / ".git").is_dir():
            return
        cache.parent.mkdir(parents=True, exist_ok=True)
        self._run(["git", "clone", "--quiet", "--no-checkout", dep.repo, str(cache)])

    def _checkout(self, dep: Dependency, cache: Path) -> None:
        self._run(["git", "-C", str(cache), "fetch", "--all", "--tags", "--prune", "--quiet"])
        remote = self._run(
            [
                "git",
                "-C",
                str(cache),
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/remotes/origin/{dep.ref}",
            ],
            check=False,
        )
        target = f"origin/{dep.ref}" if getattr(remote, "returncode", 127) == 0 else dep.ref
        self._run(["git", "-C", str(cache), "checkout", "--force", target])
        self._run(["git", "-C", str(cache), "reset", "--hard", target])

    def _sync_content(self, dep: Dependency, cache: Path) -> Path:
        target = self.target_path(dep)
        target.mkdir(parents=True, exist_ok=True)
        ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc")
        for source in sorted(cache.iterdir()):
            if source.name in {".git", "__pycache__"}:
                continue
            destination = target / source.name
            if source.is_dir():
                shutil.copytree(source, destination, dirs_exist_ok=True, ignore=ignore)
            else:
                shutil.copy2(source, destination)
        return target

    def _pip_install(self, cache: Path) -> None:
        self._run([sys.executable, "-m", "pip", "install", str(cache)])

    def update(
        self,
        *,
        dry_run: bool = False,
        module: Optional[str] = None,
    ) -> UpdateResult:
        deps = self.load()
        if module is not None:
            deps = [dep for dep in deps if dep.name == module]
            if not deps:
                raise DependencyError(f"unknown module {module!r}")
        steps = self.plan(deps)
        result = UpdateResult(steps=steps, dry_run=dry_run)
        if dry_run:
            return result

        for dep in deps:
            if not dep.enabled:
                continue
            cache = self.cache_dir(dep)
            try:
                self._clone(dep, cache)
                self._checkout(dep, cache)
                if dep.pip:
                    self._pip_install(cache)
                    result.steps.append(
                        UpdateStep(dep.name, "installed", f"pip package from {cache}")
                    )
                elif dep.type == "content":
                    target = self._sync_content(dep, cache)
                    result.steps.append(UpdateStep(dep.name, "synced", str(target)))
                else:
                    result.steps.append(UpdateStep(dep.name, "ready", str(cache)))
            except (DependencyError, OSError, shutil.Error) as exc:
                result.failures.append(f"{dep.name}: {exc}")
        return result
