from pathlib import Path

import pytest

from platypus.config import load_config
from platypus.gadget.functions import FunctionRequest, validate_request
from platypus.payloads import PayloadContext
from platypus.paths import (
    ENV_ARMING,
    ENV_BLUETOOTH,
    ENV_LOOT,
    ENV_STATE,
    ENV_WIFI,
    runtime_paths,
)


def test_default_paths_are_under_install_root(tmp_path: Path):
    paths = runtime_paths(tmp_path)

    assert paths.state_dir == tmp_path / "state"
    assert paths.loot_dir == tmp_path / "state" / "loot"
    assert paths.bluetooth_dir == tmp_path / "state" / "bluetooth"
    assert paths.wifi_dir == tmp_path / "state" / "wifi"
    assert paths.log_file == tmp_path / "state" / "platypus.log"
    assert paths.led_file == tmp_path / "state" / "led"
    assert paths.arming_image == tmp_path / "state" / "arming.img"


def test_environment_overrides_are_visible_in_render(monkeypatch, tmp_path: Path):
    state = tmp_path / "run" / "state"
    loot = tmp_path / "alt-loot"
    monkeypatch.setenv(ENV_STATE, str(state))
    monkeypatch.setenv(ENV_LOOT, str(loot))

    paths = runtime_paths(tmp_path)
    rendered = paths.render()

    assert paths.state_dir == state
    assert paths.loot_dir == loot
    assert paths.bluetooth_dir == state / "bluetooth"
    assert f"[${ENV_STATE}]" in rendered
    assert f"[${ENV_LOOT}]" in rendered


def test_prepare_creates_all_runtime_directories(tmp_path: Path):
    paths = runtime_paths(tmp_path)

    paths.prepare()

    for directory in (
        paths.state_dir,
        paths.loot_dir,
        paths.bluetooth_dir,
        paths.wifi_dir,
        paths.led_file.parent,
        paths.arming_image.parent,
    ):
        assert directory.is_dir()


def test_config_uses_overridden_bluetooth_state_dir(monkeypatch, tmp_path: Path):
    state = tmp_path / "run" / "state"
    monkeypatch.setenv(ENV_STATE, str(state))
    monkeypatch.setenv(ENV_BLUETOOTH, str(tmp_path / "bt-state"))
    monkeypatch.setenv(ENV_WIFI, str(tmp_path / "wifi-state"))

    config = load_config(tmp_path)

    assert config.bluetooth.state_dir == tmp_path / "bt-state"
    assert config.wifi.state_dir == tmp_path / "wifi-state"


def test_payload_context_uses_overridden_loot_and_led_paths(monkeypatch, tmp_path: Path):
    state = tmp_path / "run" / "state"
    monkeypatch.setenv(ENV_STATE, str(state))
    context = PayloadContext(tmp_path, mode_name="demo")

    assert context.loot_dir == state / "loot" / "demo"
    loot = context.write_loot("note.txt", "captured")
    led = context.set_led("blink_green")

    assert loot.read_text(encoding="utf-8") == "captured"
    assert led == state / "led"
    assert led.read_text(encoding="utf-8") == "blink_green\n"


def test_mass_storage_default_image_can_be_redirected(monkeypatch, tmp_path: Path):
    image = tmp_path / "alt-arming.img"
    image.write_bytes(b"\0" * 16)
    monkeypatch.setenv(ENV_ARMING, str(image))

    spec = validate_request(
        FunctionRequest("mass_storage", {"file": "state/arming.img"}),
        tmp_path,
    )

    assert spec.options["backing_file"] == str(image)


def test_web_log_page_uses_overridden_log_path(monkeypatch, tmp_path: Path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    pytest.importorskip("jinja2")
    from fastapi.testclient import TestClient

    from platypus.web.app import create_app

    state = tmp_path / "run" / "state"
    monkeypatch.setenv(ENV_STATE, str(state))
    (tmp_path / "modes").mkdir()
    (tmp_path / "payloads" / "ducky").mkdir(parents=True)

    client = TestClient(create_app(load_config(tmp_path)))
    response = client.get("/logs", auth=("platypus", "123456"))

    assert response.status_code == 200
    assert str(state / "platypus.log") in response.text
