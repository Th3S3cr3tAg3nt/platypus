import shutil
from pathlib import Path

from platypus.gadget.preflight import all_pass, run_preflight


def make_env(
    tmp_path: Path,
    *,
    udcs=("ci-udc",),
    overlay_section="[all]",
    overlay_line="dtoverlay=dwc2",
    g_ether=False,
):
    udc_root = tmp_path / "udc"
    udc_root.mkdir()
    for udc in udcs:
        (udc_root / udc).mkdir()

    configfs_root = tmp_path / "config"
    configfs_root.mkdir()
    gadget_root = configfs_root / "usb_gadget"
    gadget_root.mkdir()

    modules_root = tmp_path / "modules"
    modules_root.mkdir()
    for module in ("libcomposite", "dwc2"):
        (modules_root / module).mkdir()

    config_txt = tmp_path / "config.txt"
    config_txt.write_text(
        f"[cm5]\ndtoverlay=dwc2,dr_mode=host\n{overlay_section}\n{overlay_line}\n",
        encoding="utf-8",
    )
    cmdline = tmp_path / "cmdline.txt"
    cmdline.write_text(
        "rootwait" + (" modules-load=dwc2,g_ether" if g_ether else ""),
        encoding="utf-8",
    )
    return {
        "udc_root": udc_root,
        "configfs_root": configfs_root,
        "gadget_root": gadget_root,
        "modules_root": modules_root,
        "config_txt": config_txt,
        "cmdline": cmdline,
    }


def test_preflight_passes_healthy_system(tmp_path: Path, monkeypatch):
    env = make_env(tmp_path)
    monkeypatch.setattr(Path, "is_mount", lambda self: self == env["configfs_root"])

    results = run_preflight(**env)

    assert all_pass(results)
    assert all(result.ok for result in results)
    assert [result.name for result in results][0] == "USB device controller"


def test_preflight_ignores_overlay_in_board_specific_section(tmp_path: Path, monkeypatch):
    """The [cm5] dwc2 line must not count as an enabled gadget overlay."""
    env = make_env(
        tmp_path,
        overlay_section="[pi5]",
        overlay_line="dtoverlay=nospi10",
    )
    monkeypatch.setattr(Path, "is_mount", lambda self: self == env["configfs_root"])

    results = run_preflight(**env)
    overlay = next(result for result in results if result.name == "dwc2 overlay")

    assert not overlay.ok
    assert "under [all]" in overlay.detail


def test_preflight_reports_all_missing_prerequisites(tmp_path: Path, monkeypatch):
    env = make_env(tmp_path, udcs=(), g_ether=True)
    shutil.rmtree(env["gadget_root"])
    shutil.rmtree(env["modules_root"] / "libcomposite")
    monkeypatch.setattr(Path, "is_mount", lambda self: False)

    results = run_preflight(**env)
    by_name = {result.name: result for result in results}

    assert not by_name["USB device controller"].ok
    assert not by_name["configfs mounted"].ok
    assert not by_name["usb_gadget configfs root"].ok
    assert not by_name["libcomposite module"].ok
    assert not by_name["legacy g_ether"].ok
    assert not all_pass(results)
