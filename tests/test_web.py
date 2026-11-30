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


def test_dashboard_shows_staged_mode_and_queued_payload(client):
    web, root = client
    (root / "modes" / "stealth.yaml").write_text(
        "name: stealth\nusb:\n  functions: []\n", encoding="utf-8"
    )
    (root / "modes" / "demo.yaml").write_text(VALID_MODE, encoding="utf-8")
    (root / "modes" / "staged").write_text("demo\n", encoding="utf-8")
    (root / "state" / "staged_payload").write_text(
        "payloads/ducky/rickroll.txt\n", encoding="utf-8"
    )

    response = web.get("/", auth=AUTH)

    assert response.status_code == 200
    assert "Staged for next boot" in response.text
    assert '<p class="mode-name">demo</p>' in response.text
    assert "<code>ducky/rickroll.txt</code>" in response.text
    assert "Current mode" in response.text


def test_api_status_uses_stealth_default_when_nothing_is_staged(client):
    web, root = client
    (root / "modes" / "stealth.yaml").write_text(
        "name: stealth\nusb:\n  functions: []\n", encoding="utf-8"
    )

    payload = web.get("/api/status", auth=AUTH).json()

    assert payload["staged_mode"] == "stealth"
    assert payload["staged_mode_is_default"] is True


def test_pages_render(client):
    web, root = client

    for path in ("/", "/modes", "/payloads", "/loot", "/logs"):
        response = web.get(path, auth=AUTH)
        assert response.status_code == 200, path
        assert "Platypus" in response.text
        assert 'id="offline-overlay"' in response.text
        assert 'class="ping-spinner"' in response.text


def test_inline_handlers_quote_json_arguments_safely(client):
    web, root = client
    (root / "payloads" / "ducky" / "rickroll.txt").write_text("REM demo\n", encoding="utf-8")
    (root / "state" / "applied_mode").write_text("hid_only\n", encoding="utf-8")

    payloads = web.get("/payloads", auth=AUTH).text
    modes = web.get("/modes", auth=AUTH).text
    editor = web.get("/payloads/edit?path=ducky/rickroll.txt", auth=AUTH).text

    assert 'onclick="runPayload(' not in payloads
    assert 'onclick=\'runPayload("ducky/rickroll.txt")\'' in payloads
    assert 'onclick="stageMode(' not in modes
    assert 'onclick=\'saveFile("payload", "ducky/rickroll.txt")\'' in editor


def test_api_status_reports_staged_and_current_modes(client):
    web, root = client
    (root / "state" / "current_mode").write_text("hid_only\n", encoding="utf-8")

    payload = web.get("/api/status", auth=AUTH).json()

    assert payload["staged_mode"] is None
    assert payload["current_mode"] == "hid_only"
    assert payload["staged_payload"] is None
    assert payload["default_mode"] == "stealth"
    # Deprecated aliases remain available for older clients.
    assert payload["active_mode"] is None
    assert payload["applied_mode"] == "hid_only"


def test_api_status_reads_legacy_applied_mode(client):
    web, root = client
    (root / "state" / "applied_mode").write_text("hid_only\n", encoding="utf-8")

    assert web.get("/api/status", auth=AUTH).json()["current_mode"] == "hid_only"


def test_api_status_sets_no_cache_headers(client):
    web, root = client

    response = web.get("/api/status", auth=AUTH)

    assert "no-store" in response.headers["cache-control"]
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["expires"] == "0"


def test_modes_page_shows_current_and_staged_mode_boxes(client):
    web, root = client
    (root / "modes" / "demo.yaml").write_text(VALID_MODE, encoding="utf-8")
    (root / "modes" / "other.yaml").write_text(
        VALID_MODE.replace("name: demo", "name: other"), encoding="utf-8"
    )
    (root / "modes" / "staged").write_text("demo\n", encoding="utf-8")
    (root / "state" / "current_mode").write_text("hid_only\n", encoding="utf-8")

    response = web.get("/modes", auth=AUTH)

    assert response.status_code == 200
    assert "Current mode" in response.text
    assert "Staged mode" in response.text
    assert '<p class="mode-name">hid_only</p>' in response.text
    assert '<p class="mode-name">demo</p>' in response.text
    # Apply now and Reboot now live in the staged box and act on its mode.
    assert 'onclick=\'applyMode("demo.yaml")\'' in response.text
    assert "onclick='rebootNow()'" in response.text
    assert 'onclick=\'stageMode("other.yaml")\'' in response.text
    assert ">Stage for next boot</button>" in response.text


def test_mode_apply_endpoint_applies_without_changing_staged(client, monkeypatch):
    web, root = client
    (root / "modes" / "demo.yaml").write_text(VALID_MODE, encoding="utf-8")
    (root / "modes" / "staged").write_text("demo\n", encoding="utf-8")
    applied = []

    class FakeOrchestrator:
        def __init__(self, install_root):
            assert Path(install_root) == root

        def apply_mode(self, name):
            applied.append(name)
            return type("Result", (), {"mode": name})()

    monkeypatch.setattr("platypus.web.app.Orchestrator", FakeOrchestrator)

    response = web.post("/api/modes/demo.yaml/apply", auth=AUTH)

    assert response.status_code == 200
    assert response.json() == {"ok": True, "current": "demo", "applied": "demo"}
    assert applied == ["demo"]
    assert (root / "modes" / "staged").read_text().strip() == "demo"


def test_reboot_endpoint_schedules_a_detached_reboot(client, monkeypatch):
    web, root = client
    calls = []

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr("platypus.web.app.subprocess.Popen", fake_popen)

    response = web.post("/api/system/reboot", auth=AUTH)

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert calls and "systemctl reboot" in calls[0][0][-1]
    assert calls[0][1]["start_new_session"] is True


def test_payloads_page_hides_non_payload_files(client):
    web, root = client
    (root / "payloads" / ".gitkeep").write_text("", encoding="utf-8")
    (root / "payloads" / "README.md").write_text("# notes\n", encoding="utf-8")
    (root / "payloads" / "ducky" / "rickroll.txt").write_text("REM demo\n", encoding="utf-8")

    response = web.get("/payloads", auth=AUTH)

    assert "ducky/rickroll.txt" in response.text
    assert ".gitkeep" not in response.text
    assert "README.md" not in response.text


def test_payload_staging_round_trip_and_delete(client):
    web, root = client
    (root / "payloads" / "ducky" / "rickroll.txt").write_text("REM demo\n", encoding="utf-8")

    staged = web.post("/api/payloads/ducky/rickroll.txt/stage", auth=AUTH)
    assert staged.status_code == 200
    assert staged.json()["staged"] == "ducky/rickroll.txt"
    assert (root / "state" / "staged_payload").read_text().strip() == (
        "payloads/ducky/rickroll.txt"
    )

    page = web.get("/payloads", auth=AUTH)
    assert "Staged for next boot" in page.text
    assert "<code>ducky/rickroll.txt</code>" in page.text
    assert web.get("/api/status", auth=AUTH).json()["staged_payload"] == (
        "ducky/rickroll.txt"
    )

    assert web.post("/api/payloads/ducky/rickroll.txt/delete", auth=AUTH).status_code == 200
    assert not (root / "state" / "staged_payload").exists()


def test_unstage_clears_staged_payload(client):
    web, root = client
    (root / "payloads" / "ducky" / "rickroll.txt").write_text("REM demo\n", encoding="utf-8")
    web.post("/api/payloads/ducky/rickroll.txt/stage", auth=AUTH)

    response = web.post("/api/staged-payload/clear", auth=AUTH)

    assert response.status_code == 200
    assert response.json() == {"ok": True, "removed": True}
    assert not (root / "state" / "staged_payload").exists()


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

    staged = web.post("/api/modes/demo.yaml/stage", auth=AUTH)
    assert staged.json()["staged"] == "demo"
    assert (root / "modes" / "staged").read_text().strip() == "demo"
    # The old route remains as a compatibility alias.
    legacy = web.post("/api/modes/demo.yaml/activate", auth=AUTH)
    assert legacy.json()["staged"] == "demo"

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

    rejected = web.post(
        "/api/payloads",
        json={"name": "notes.md", "content": "# not a payload\n"},
        auth=AUTH,
    )
    assert rejected.status_code == 400
    assert "unsupported payload extension" in rejected.json()["detail"]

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
