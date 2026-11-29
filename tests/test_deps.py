import subprocess
import sys
from pathlib import Path

import pytest

from platypus.deps import DependencyError, DependencyManager, safe_name


class FakeRunner:
    def __init__(self, fail_contains=None) -> None:
        self.commands = []
        self.fail_contains = fail_contains

    def __call__(self, argv):
        command = list(argv)
        self.commands.append(command)
        if self.fail_contains and self.fail_contains in command:
            return subprocess.CompletedProcess(command, 1, "", "simulated failure")
        if "clone" in command:
            Path(command[-1]).mkdir(parents=True, exist_ok=True)
        if "--verify" in command:
            return subprocess.CompletedProcess(command, 0, "refs/remotes/origin/main\n", "")
        if "--short" in command and "HEAD" in command:
            return subprocess.CompletedProcess(command, 0, "abc1234\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")


def write_deps(root: Path, body: str) -> None:
    (root / "deps.yaml").write_text(body, encoding="utf-8")


CONTENT_DEP = """\
modules:
  - name: community-ducky
    repo: https://example.test/payloads.git
    ref: main
    path: payloads/community/ducky
    type: content
"""


def test_load_parses_module_and_keeps_disabled_entries(tmp_path: Path):
    write_deps(
        tmp_path,
        CONTENT_DEP
        + """\
  - name: placeholder
    repo: https://example.test/placeholder.git
    ref: v1
    enabled: false
""",
    )

    deps = DependencyManager(tmp_path).load()

    assert [dep.name for dep in deps] == ["community-ducky", "placeholder"]
    assert deps[0].ref == "main"
    assert deps[0].path == "payloads/community/ducky"
    assert deps[1].enabled is False


def test_load_rejects_enabled_module_without_repo(tmp_path: Path):
    write_deps(tmp_path, "modules:\n  - name: broken\n")

    with pytest.raises(DependencyError, match="no repo"):
        DependencyManager(tmp_path).load()


def test_dry_run_does_not_run_commands(tmp_path: Path):
    write_deps(tmp_path, CONTENT_DEP)
    runner = FakeRunner()

    result = DependencyManager(tmp_path, runner=runner).update(dry_run=True)

    assert result.dry_run is True
    assert "Update plan" in result.render()
    assert "community-ducky" in result.render()
    assert runner.commands == []
    assert not (tmp_path / "third_party").exists()


def test_update_clones_fetches_and_checks_out_ref(tmp_path: Path):
    write_deps(tmp_path, CONTENT_DEP)
    runner = FakeRunner()
    manager = DependencyManager(tmp_path, runner=runner)

    result = manager.update()

    assert result.ok
    cache = tmp_path / "third_party" / "community-ducky"
    assert ["git", "clone", "--quiet", "--no-checkout",
            "https://example.test/payloads.git", str(cache)] in runner.commands
    assert ["git", "-C", str(cache), "fetch", "--all", "--tags", "--prune", "--quiet"] in runner.commands
    assert ["git", "-C", str(cache), "checkout", "--force", "origin/main"] in runner.commands
    assert ["git", "-C", str(cache), "reset", "--hard", "origin/main"] in runner.commands
    assert (tmp_path / "payloads" / "community" / "ducky").is_dir()


def test_update_syncs_content_from_cached_checkout(tmp_path: Path):
    write_deps(tmp_path, CONTENT_DEP)
    cache = tmp_path / "third_party" / "community-ducky"
    (cache / ".git").mkdir(parents=True)
    (cache / "example.txt").write_text("remote payload", encoding="utf-8")

    result = DependencyManager(tmp_path, runner=FakeRunner()).update()

    assert result.ok
    target = tmp_path / "payloads" / "community" / "ducky" / "example.txt"
    assert target.read_text(encoding="utf-8") == "remote payload"


def test_pip_module_is_installed_with_active_python(tmp_path: Path):
    write_deps(
        tmp_path,
        """\
modules:
  - name: helper
    repo: https://example.test/helper.git
    ref: v0.3.1
    pip: true
""",
    )
    runner = FakeRunner()
    cache = tmp_path / "third_party" / "helper"

    result = DependencyManager(tmp_path, runner=runner).update()

    assert result.ok
    assert [sys.executable, "-m", "pip", "install", str(cache)] in runner.commands


def test_update_records_failures_without_aborting(tmp_path: Path):
    write_deps(
        tmp_path,
        """\
modules:
  - name: helper
    repo: https://example.test/helper.git
    pip: true
""",
    )
    runner = FakeRunner(fail_contains="pip")

    result = DependencyManager(tmp_path, runner=runner).update()

    assert result.ok is False
    assert any("helper" in failure for failure in result.failures)


def test_target_path_rejects_escape(tmp_path: Path):
    write_deps(
        tmp_path,
        CONTENT_DEP.replace("payloads/community/ducky", "../escape"),
    )

    with pytest.raises(DependencyError, match="escapes install root"):
        DependencyManager(tmp_path).target_path(DependencyManager(tmp_path).load()[0])


def test_status_shows_cached_revision(tmp_path: Path):
    write_deps(tmp_path, CONTENT_DEP)

    status = DependencyManager(tmp_path, runner=FakeRunner()).status()

    assert "External modules:" in status
    assert "community-ducky" in status
    assert "abc1234" in status


def test_safe_name_handles_odd_names():
    assert safe_name("Community Ducky!") == "Community-Ducky"
