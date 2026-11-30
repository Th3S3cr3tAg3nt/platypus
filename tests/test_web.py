from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("jinja2")

from fastapi.testclient import TestClient  # noqa: E402

from platypus.config import load_config, save_config_value  # noqa: E402
from platypus.payloads import PayloadResult  # noqa: E402
from platypus.web.app import create_app  # noqa: E402

AUTH = ("platypus", "123456")
VALID_MODE = "name: demo\nusb:\n  functions: [hid]\npayload: []\n"


@pytest.fixture
def client(tmp_path: Path):
    (tmp_path / "modes").mkdir()
    (tmp_path / "payloads" / "ducky").mkdir(parents=True)
    (tmp_path / "state" / "loot").mkdir(parents=True)
    app = create_app(load_config(tmp_path))
    return TestClient(app), tmp_path


def test_web_requires_basic_auth(client):
    web, root = client

    assert web.get("/").status_code == 401
    assert web.get("/", auth=("platypus", "wrong")).status_code == 401
    assert web.get("/api/status", auth=AUTH).status_code == 200


def test_api_status_includes_wifi_without_exposing_psk(client):
    web, root = client

    payload = web.get("/api/status", auth=AUTH).json()

    assert "wifi" in payload
    assert "psk" not in payload["wifi"]


def test_dashboard_does_not_leak_wifi_psk(client):
    web, root = client
    secret = "super-secret-wifi-passphrase"
    save_config_value(root, "wifi", "psk", secret)
    app = create_app(load_config(root))
    web = TestClient(app)

    dashboard = web.get("/", auth=AUTH)

    assert dashboard.status_code == 200
    assert secret not in dashboard.text
    assert "PSK       : configured" in dashboard.text
    assert "psk" not in web.get("/api/status", auth=AUTH).json()["wifi"]


def test_pages_render(client):
    web, root = client

    for path in ("/", "/modes", "/payloads", "/loot", "/logs"):
        response = web.get(path, auth=AUTH)
        assert response.status_code == 200, path
        assert "Platypus" in response.text


def test_inline_handlers_quote_json_arguments_safely(client):
    web, root = client
    (root / "payloads" / "ducky" / "rickroll.txt").write_text("REM demo\n", encoding="utf-8")
    (root / "state" / "applied_mode").write_text("hid_only\n", encoding="utf-8")

    payloads = web.get("/payloads", auth=AUTH).text
    modes = web.get("/modes", auth=AUTH).text
    editor = web.get("/payloads/edit?path=ducky/rickroll.txt", auth=AUTH).text

    assert 'onclick="runPayload(' not in payloads
    assert 'onclick=\'runPayload("ducky/rickroll.txt")\'' in payloads
    assert 'onclick="activateMode(' not in modes
    assert 'onclick=\'saveFile("payload", "ducky/rickroll.txt")\'' in editor


def test_api_status_reports_applied_mode(client):
    web, root = client
    (root / "state" / "applied_mode").write_text("hid_only\n", encoding="utf-8")

    payload = web.get("/api/status", auth=AUTH).json()

    assert payload["active_mode"] is None
    assert payload["applied_mode"] == "hid_only"


def test_modes_page_shows_applied_mode(client):
    web, root = client
    (root / "state" / "applied_mode").write_text("hid_only\n", encoding="utf-8")

    response = web.get("/modes", auth=AUTH)

    assert response.status_code == 200
    assert "Active mode (next boot)" in response.text
    assert "Applied USB mode (right now):</strong> hid_only" in response.text


def test_web_records_activity_log(client):
    web, root = client

    web.get("/", auth=("platypus", "wrong"))
    web.post("/api/modes", json={"name": "demo.yaml", "content": VALID_MODE}, auth=AUTH)
    (root / "state" / "loot" / "note.txt").write_text("x", encoding="utf-8")
    web.post("/api/loot/note.txt/delete", auth=AUTH)

    log = (root / "state" / "platypus.log").read_text(encoding="utf-8")
    assert "AUTH client=" in log and "result=denied" in log
    assert "MODE_UPLOAD path=demo.yaml" in log
    assert "LOOT_DELETE path=note.txt" in log

    logs_page = web.get("/logs", auth=AUTH)
    assert "MODE_UPLOAD path=demo.yaml" in logs_page.text


def test_mode_upload_validate_activate_and_delete(client):
    web, root = client

    response = web.post("/api/modes", json={"name": "demo.yaml", "content": VALID_MODE}, auth=AUTH)
    assert response.status_code == 200
    assert (root / "modes" / "demo.yaml").is_file()

    assert web.post("/api/modes/demo.yaml/activate", auth=AUTH).json()["active"] == "demo"
    assert (root / "modes" / "active").read_text().strip() == "demo"

    assert web.get("/modes/edit?path=demo.yaml", auth=AUTH).status_code == 200
    bad = web.put("/api/modes/demo.yaml", json={"content": "name: broken\n"}, auth=AUTH)
    assert bad.status_code == 400

    assert web.post("/api/modes/demo.yaml/delete", auth=AUTH).status_code == 200
    assert not (root / "modes" / "demo.yaml").exists()


def test_path_traversal_is_rejected(client):
    web, root = client

    response = web.post(
        "/api/modes",
        json={"name": "../escape.yaml", "content": VALID_MODE},
        auth=AUTH,
    )
    assert response.status_code == 400
    assert not (root / "escape.yaml").exists()


def test_payload_upload_validation_and_run(client, monkeypatch):
    web, root = client

    good = web.post(
        "/api/payloads",
        json={"name": "ducky/safe.txt", "content": "LED green\nLOOT note hi\n"},
        auth=AUTH,
    )
    assert good.status_code == 200

    bad = web.put(
        "/api/payloads/ducky/safe.txt",
        json={"content": "NOT_A_COMMAND foo\n"},
        auth=AUTH,
    )
    assert bad.status_code == 400

    class FakeRunner:
        def __init__(self, context):
            self.context = context

        def run_one(self, payload):
            assert payload["type"] == "ducky"
            return PayloadResult("ducky", payload["file"], True, actions=["LED set to green"])

    monkeypatch.setattr("platypus.web.app.PayloadRunner", FakeRunner)

    result = web.post("/api/payloads/ducky/safe.txt/run", auth=AUTH)
    assert result.status_code == 200
    assert result.json()["ok"] is True
    assert result.json()["actions"] == ["LED set to green"]


def test_loot_download_and_delete(client):
    web, root = client
    target = root / "state" / "loot" / "note.txt"
    target.write_text("hello loot", encoding="utf-8")

    response = web.get("/api/loot/note.txt/download", auth=AUTH)
    assert response.status_code == 200
    assert response.text == "hello loot"

    assert web.post("/api/loot/note.txt/delete", auth=AUTH).status_code == 200
    assert not target.exists()
