from pathlib import Path

import pytest

from platypus.modes import (
    DEFAULT_MODE_NAME,
    InvalidMode,
    ModeNotFound,
    list_modes,
    load_mode,
    load_mode_by_name,
    read_staged_mode,
    resolve_mode_path,
    staged_mode_or_default,
    write_staged_mode,
)

REPO_MODES = Path(__file__).resolve().parents[1] / "modes"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A minimal install tree containing the shipped Phase 2 modes."""
    install_root = tmp_path / "install"
    (install_root / "modes").mkdir(parents=True)
    (install_root / "state").mkdir()
    (install_root / "state" / "arming.img").write_bytes(b"\0" * 16)
    for relative in (
        "stealth.yaml",
        "arming.yaml",
        "examples/hid_ecm.yaml",
        "examples/attack.yaml",
    ):
        source = REPO_MODES / relative
        target = install_root / "modes" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return install_root


def test_load_mode_parses_usb_and_metadata(root: Path):
    mode = load_mode(root / "modes" / "arming.yaml", install_root=root)

    assert mode.name == "arming"
    assert mode.description
    assert [request.name for request in mode.usb.functions] == ["mass_storage"]
    assert mode.usb.functions[0].options["file"] == "state/arming.img"
    assert mode.led == "solid_green"
    assert mode.on_finish == "none"
    assert mode.payload == []


def test_resolve_mode_path_and_load_by_name_search_subdirectories(root: Path):
    path = resolve_mode_path("hid_ecm", root / "modes")
    assert path.name == "hid_ecm.yaml"
    assert load_mode_by_name("hid_ecm", root / "modes", install_root=root).name == "hid_ecm"

    with pytest.raises(ModeNotFound):
        resolve_mode_path("does_not_exist", root / "modes")


def test_load_mode_rejects_missing_usb_section(tmp_path: Path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: bad\npayload: []\n", encoding="utf-8")
    with pytest.raises(InvalidMode, match="no 'usb' section"):
        load_mode(bad, install_root=tmp_path)


def test_list_modes_skips_invalid_files_and_sorts(root: Path):
    (root / "modes" / "broken.yaml").write_text("name: broken\n", encoding="utf-8")
    modes = list_modes(root / "modes", install_root=root)

    names = [mode.name for mode in modes]
    assert "arming" in names
    assert "attack" in names
    assert "hid_ecm" in names
    assert "broken" not in names
    assert names == sorted(names)


def test_staged_mode_pointer(root: Path):
    assert read_staged_mode(root / "modes") is None
    assert staged_mode_or_default(root / "modes") == DEFAULT_MODE_NAME

    path = write_staged_mode(root / "modes", "arming")
    assert path == root / "modes" / "staged"
    assert read_staged_mode(root / "modes") == "arming"

    with pytest.raises(InvalidMode):
        write_staged_mode(root / "modes", "arming\nattack")


def test_legacy_active_pointer_is_read_and_migrated(root: Path):
    legacy = root / "modes" / "active"
    legacy.write_text("arming\n", encoding="utf-8")

    assert read_staged_mode(root / "modes") == "arming"

    path = write_staged_mode(root / "modes", "hid_ecm")
    assert path == root / "modes" / "staged"
    assert not legacy.exists()
    assert read_staged_mode(root / "modes") == "hid_ecm"


def test_payload_entries_are_normalized(root: Path):
    mode = load_mode(root / "modes" / "examples" / "attack.yaml", install_root=root)
    assert mode.payload == [
        {"type": "ducky", "file": "payloads/ducky/example.txt", "requires": []}
    ]
    assert mode.on_finish == "none"


def test_stealth_mode_has_no_usb_functions(root: Path):
    mode = load_mode(root / "modes" / "stealth.yaml", install_root=root)

    assert mode.name == DEFAULT_MODE_NAME
    assert mode.usb.functions == []
    assert mode.payload == []
    assert mode.on_finish == "none"


def test_string_payloads_keep_the_extension_inferred_type(root: Path):
    (root / "modes" / "inferred.yaml").write_text(
        "name: inferred\nusb:\n  functions: [hid]\n"
        "payload:\n  - payloads/python/hello.py\n  - payloads/bash/hello.sh\n",
        encoding="utf-8",
    )

    mode = load_mode(root / "modes" / "inferred.yaml", install_root=root)

    assert [entry["file"] for entry in mode.payload] == [
        "payloads/python/hello.py",
        "payloads/bash/hello.sh",
    ]
    assert all("type" not in entry for entry in mode.payload)
