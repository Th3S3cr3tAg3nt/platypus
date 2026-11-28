from pathlib import Path

import pytest

from platypus.gadget.errors import InvalidSpec
from platypus.gadget.manager import GadgetSpec
from platypus.gadget.profiles import BUILTIN_PROFILES, get_builtin_profile, load_profile


def test_from_mapping_parses_usb_section():
    spec = GadgetSpec.from_mapping(
        {
            "name": "quickcreds",
            "usb": {
                "functions": ["hid", {"name": "mass_storage", "file": "state/arming.img"}],
                "vid": "0x1d6b",
                "pid": "0x0104",
                "max_power": "300",
            },
        },
        name="platypus",
        install_root="/opt/platypus",
    )

    assert spec.vid == 0x1D6B
    assert spec.pid == 0x0104
    assert spec.max_power == 300
    assert [request.name for request in spec.functions] == ["hid", "mass_storage"]
    assert spec.functions[1].options["file"] == "state/arming.img"


def test_from_mapping_accepts_bare_usb_mapping():
    spec = GadgetSpec.from_mapping({"functions": ["acm"]})
    assert [request.name for request in spec.functions] == ["acm"]


def test_from_mapping_rejects_invalid_functions():
    with pytest.raises(InvalidSpec):
        GadgetSpec.from_mapping({"functions": [42]})


def test_load_profile_from_yaml(tmp_path: Path):
    path = tmp_path / "profile.yaml"
    path.write_text(
        "name: hid_only\nusb:\n  functions:\n    - hid\n  vid: '0x1234'\n",
        encoding="utf-8",
    )

    spec = load_profile(path, name="platypus")
    assert spec.vid == 0x1234
    assert spec.name == "platypus"


def test_builtin_profiles_are_valid():
    assert BUILTIN_PROFILES
    for profile in BUILTIN_PROFILES.values():
        assert profile.functions
        assert profile.name == "platypus"


def test_unknown_builtin_profile_raises():
    with pytest.raises(InvalidSpec):
        get_builtin_profile("nope")
