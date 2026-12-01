import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PIL")

from platypus.config import load_config  # noqa: E402
from platypus.display import EPaperPanel, PanelError, gather_status, render  # noqa: E402
from platypus.display.render import HEIGHT, WIDTH, write_preview  # noqa: E402
from platypus.display.service import refresh, run_loop  # noqa: E402
from platypus.display.status import DisplayStatus  # noqa: E402
from platypus.modes import write_staged_mode  # noqa: E402
from platypus.orchestrator import Orchestrator  # noqa: E402
from platypus.staging import write_staged_payload  # noqa: E402


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "modes").mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / "modes" / "stealth.yaml").write_text(
        "name: stealth\nusb:\n  functions: []\n", encoding="utf-8"
    )
    (tmp_path / "modes" / "arming.yaml").write_text(
        "name: arming\nusb:\n  functions: [hid]\n", encoding="utf-8"
    )
    return tmp_path


class FakeDriver:
    FULL_UPDATE = 0

    def __init__(self, init_result=0):
        self.init_result = init_result
        self.calls = []

    def init(self, update):
        self.calls.append(("init", update))
        return self.init_result

    def getbuffer(self, image):
        self.calls.append(("getbuffer", image.size))
        return b"buffer"

    def display(self, buffer):
        self.calls.append(("display", buffer))

    def sleep(self):
        self.calls.append(("sleep",))


class FakePanel:
    def __init__(self, fail_times=0):
        self.shown = []
        self.fail_times = fail_times

    def show(self, image):
        if self.fail_times:
            self.fail_times -= 1
            raise PanelError("panel busy")
        self.shown.append(image)


def test_status_reports_default_stealth_and_no_payload(root: Path):
    status = gather_status(root)

    assert status.staged_mode == "stealth"
    assert status.staged_mode_is_default is True
    assert status.current_mode is None
    assert status.armed is False


def test_status_reports_staged_mode_current_mode_and_payload(root: Path):
    write_staged_mode(root / "modes", "arming")
    (root / "state" / "current_mode").write_text("stealth\n", encoding="utf-8")
    write_staged_payload(root, "payloads/ducky/rickroll.txt")

    status = gather_status(root)

    assert status.staged_mode == "arming"
    assert status.staged_mode_is_default is False
    assert status.current_mode == "stealth"
    assert status.staged_payload == "ducky/rickroll.txt"
    assert status.armed is True


def test_armed_screen_has_a_black_banner_and_safe_screen_does_not(root: Path):
    safe = render(DisplayStatus("stealth", "arming", False, None))
    armed = render(DisplayStatus("stealth", "arming", False, "ducky/rickroll.txt"))

    assert safe.size == (WIDTH, HEIGHT) == armed.size
    assert armed.tobytes() != safe.tobytes()
    top_black = sum(1 for x in range(WIDTH) for y in range(40) if armed.getpixel((x, y)) == 0)
    safe_top_black = sum(1 for x in range(WIDTH) for y in range(20) if safe.getpixel((x, y)) == 0)
    assert top_black > WIDTH * 30
    assert safe_top_black < WIDTH * 3


def test_long_names_are_truncated_not_clipped_off_screen(root: Path):
    image = render(
        DisplayStatus(None, "x" * 80, True, "ducky/" + "a" * 120 + ".txt")
    )
    assert image.size == (WIDTH, HEIGHT)


def test_preview_writes_a_png(tmp_path: Path):
    path = write_preview(DisplayStatus("a", "b", False, None), tmp_path / "out" / "p.png")
    assert path.is_file()
    assert path.read_bytes()[:4] == b"\x89PNG"


def test_unknown_model_is_rejected():
    with pytest.raises(PanelError, match="unknown display model"):
        EPaperPanel("epd9999")


def test_show_drives_init_display_and_sleep(root: Path):
    driver = FakeDriver()
    panel = EPaperPanel("epd2in13_V2", driver_factory=lambda: driver)

    panel.show(render(DisplayStatus("a", "b", False, None)))

    assert [call[0] for call in driver.calls] == ["init", "getbuffer", "display", "sleep"]
    assert driver.calls[0] == ("init", 0)
    assert driver.calls[1] == ("getbuffer", (WIDTH, HEIGHT))


def test_failed_init_is_reported_without_sleeping_the_panel(root: Path):
    driver = FakeDriver(init_result=-1)
    panel = EPaperPanel("epd2in13_V2", driver_factory=lambda: driver)

    with pytest.raises(PanelError, match="did not initialise"):
        panel.show(render(DisplayStatus("a", "b", False, None)))
    assert ("sleep",) not in driver.calls


def test_wrong_image_size_is_rejected():
    panel = EPaperPanel("epd2in13_V2", driver_factory=FakeDriver)
    from PIL import Image

    with pytest.raises(PanelError, match="panel needs"):
        panel.show(Image.new("1", (10, 10), 1))


def test_missing_driver_explains_what_to_check(monkeypatch):
    panel = EPaperPanel("epd2in13_V2")
    import builtins

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if "waveshare" in name:
            raise ImportError("no spidev")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    with pytest.raises(PanelError, match="dtparam=spi=on"):
        panel.show(render(DisplayStatus("a", "b", False, None)))


def test_refresh_only_redraws_when_status_changes(root: Path):
    panel = FakePanel()
    first = refresh(root, panel, None)
    second = refresh(root, panel, first)
    assert len(panel.shown) == 1

    write_staged_payload(root, "payloads/ducky/rickroll.txt")
    third = refresh(root, panel, second)
    assert len(panel.shown) == 2
    assert third.armed is True


def test_run_loop_once_reports_success_and_failure(root: Path):
    assert run_loop(root, FakePanel(), 5, once=True) == 0
    logged = []
    assert run_loop(root, FakePanel(fail_times=1), 5, once=True, log=logged.append) == 1
    assert "panel busy" in logged[0]


def test_run_loop_keeps_going_after_a_failure_and_backs_off(root: Path):
    panel = FakePanel(fail_times=2)
    waits = []
    logged = []
    code = run_loop(
        root,
        panel,
        interval=5,
        iterations=4,
        sleep=waits.append,
        log=logged.append,
    )

    assert code == 0
    assert len(logged) == 2
    assert waits[0] == 10  # 5 * 2 after the first failure
    assert waits[1] == 20  # 5 * 4 after the second
    assert len(panel.shown) == 1


def test_display_config_defaults_to_off(tmp_path: Path):
    (tmp_path / "config").mkdir()
    cfg = load_config(tmp_path)

    assert cfg.display.enabled is False
    assert cfg.display.model == "epd2in13_V2"
    assert cfg.display.interval == 5.0


def test_display_config_can_be_enabled(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config.yaml").write_text(
        "display:\n  enabled: true\n  interval: 2\n", encoding="utf-8"
    )
    cfg = load_config(tmp_path)

    assert cfg.display.enabled is True
    assert cfg.display.interval == 2.0


def test_cli_imports_without_pillow():
    # A default install has no Pillow; only display commands should need it.
    code = """
import sys
class BlockPIL:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'PIL' or fullname.startswith('PIL.'):
            raise ImportError('PIL is not installed')
sys.meta_path.insert(0, BlockPIL())
from platypus.cli import main
"""
    env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True)

    assert result.returncode == 0, result.stderr.decode()
