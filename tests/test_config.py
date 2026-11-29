from pathlib import Path

from platypus.config import Config, deep_merge, host_from_address, load_config


def test_deep_merge_keeps_nested_defaults():
    base = {"a": {"x": 1, "y": 2}, "b": 3}
    merged = deep_merge(base, {"a": {"y": 9}, "c": 4})

    assert merged == {"a": {"x": 1, "y": 9}, "b": 3, "c": 4}
    assert base == {"a": {"x": 1, "y": 2}, "b": 3}


def test_host_from_address():
    assert host_from_address("10.42.0.1/24") == "10.42.0.1"
    assert host_from_address("192.168.5.1") == "192.168.5.1"


def test_load_config_uses_embedded_defaults(tmp_path: Path):
    cfg = load_config(tmp_path)

    assert isinstance(cfg, Config)
    assert cfg.root == tmp_path
    assert cfg.bluetooth.adapter == "hci0"
    assert cfg.bluetooth.bridge == "br0"
    assert cfg.web.auth_enabled is True
    assert cfg.web.pin == "123456"
    assert cfg.web_host() == "10.42.0.1"
    assert cfg.web_url() == "http://10.42.0.1:8080/"


def test_legacy_bluetooth_pin_and_port_are_used_as_web_defaults(tmp_path: Path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.yaml").write_text(
        "bluetooth:\n  pin: legacy-pin\n  web_port: 9000\n",
        encoding="utf-8",
    )

    cfg = load_config(tmp_path)

    assert cfg.web.pin == "legacy-pin"
    assert cfg.web.port == 9000


def test_load_config_applies_override_file_and_mapping(tmp_path: Path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.yaml").write_text(
        "device:\n  name_prefix: Fish\n"
        "bluetooth:\n  address: 172.20.0.1/24\n  web_port: 9000\n"
        "web:\n  pin: secret\n",
        encoding="utf-8",
    )

    cfg = load_config(
        tmp_path,
        overrides={"web": {"host": "127.0.0.1", "port": 9001}},
    )

    assert cfg.bluetooth.name_prefix == "Fish"
    assert cfg.web.pin == "secret"
    assert cfg.web.port == 9001
    assert cfg.web_host() == "127.0.0.1"
    assert cfg.web_url() == "http://127.0.0.1:9001/"
