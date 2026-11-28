"""Built-in gadget profiles and YAML profile loading."""

from pathlib import Path
from typing import Any, Dict

import yaml

from .errors import InvalidSpec
from .functions import FunctionRequest
from .manager import GadgetSpec


def _profile(functions, product: str, **kwargs: Any) -> GadgetSpec:
    return GadgetSpec(
        product=product,
        functions=list(functions),
        **kwargs,
    )


BUILTIN_PROFILES: Dict[str, GadgetSpec] = {
    "hid_only": _profile(
        [FunctionRequest("hid")],
        "Platypus HID",
    ),
    "ecm_only": _profile(
        [FunctionRequest("ecm")],
        "Platypus ECM Network",
    ),
    "rndis_only": _profile(
        [FunctionRequest("rndis")],
        "Platypus RNDIS Network",
    ),
    "storage_only": _profile(
        [FunctionRequest("mass_storage", {"file": "state/arming.img"})],
        "Platypus Storage",
    ),
    "acm_only": _profile(
        [FunctionRequest("acm")],
        "Platypus Serial",
    ),
    "hid_ecm": _profile(
        [FunctionRequest("hid"), FunctionRequest("ecm")],
        "Platypus HID + ECM",
    ),
    "hid_storage": _profile(
        [FunctionRequest("hid"), FunctionRequest("mass_storage", {"file": "state/arming.img"})],
        "Platypus HID + Storage",
    ),
}


def get_builtin_profile(name: str) -> GadgetSpec:
    try:
        return BUILTIN_PROFILES[name]
    except KeyError as exc:
        available = ", ".join(sorted(BUILTIN_PROFILES))
        raise InvalidSpec(f"unknown profile {name!r}; available: {available}") from exc


def load_profile(path: Path, name: str) -> GadgetSpec:
    """Load a mode/profile YAML file and extract its gadget specification."""

    with Path(path).open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if data is None:
        raise InvalidSpec(f"profile file is empty: {path}")
    return GadgetSpec.from_mapping(data, name=name)
