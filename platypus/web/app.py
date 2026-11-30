"""Authenticated management web UI for Platypus.

The application is created with an explicit :class:`~platypus.config.Config`
so it can be exercised in tests against a temporary install root.  It is
served from the Bluetooth bridge IP by default, but the bind host is
configurable for local validation.
"""

import base64
import hmac
import os
import subprocess
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from ..bluetooth import BluetoothManager
from ..config import Config, load_config
from ..gadget import GadgetManager
from ..gadget.errors import GadgetError
from ..log import record, tail
from ..modes import (
    DEFAULT_MODE_NAME,
    MODE_SUFFIXES,
    ModeError,
    list_modes,
    load_mode,
    read_staged_mode,
    staged_mode_or_default,
    write_staged_mode,
)
from ..orchestrator import Orchestrator, read_current_mode
from ..requirements import (
    RequirementError,
    default_probe,
    describe_missing,
    payload_requirements,
)
from ..paths import runtime_paths
from ..payloads import (
    PAYLOAD_SUFFIXES,
    PayloadContext,
    PayloadError,
    PayloadResult,
    PayloadRunner,
    infer_payload_type,
    validate_script,
)
from ..staging import (
    clear_staged_payload,
    payload_display_path,
    read_staged_payload,
    staged_payload_file,
    write_staged_payload,
)
from ..wifi import WifiManager

MAX_FILE_BYTES = 512 * 1024
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _auth_error() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Authentication required",
        headers={"WWW-Authenticate": 'Basic realm="Platypus", charset="UTF-8"'},
    )


def _safe_relative(base: Path, raw: str) -> Path:
    if not raw or "\x00" in raw:
        raise HTTPException(status_code=400, detail="empty or invalid path")
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise HTTPException(status_code=400, detail="path must stay inside the install root")
    target = (base / candidate).resolve()
    try:
        target.relative_to(base.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="path escapes the install root") from exc
    return target


def _list_files(base: Path, suffixes: Optional[tuple] = None) -> List[Dict[str, Any]]:
    if not base.is_dir():
        return []
    entries: List[Dict[str, Any]] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(base)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if suffixes and path.suffix.lower() not in suffixes:
            continue
        stat = path.stat()
        entries.append(
            {
                "path": str(relative),
                "name": path.name,
                "size": stat.st_size,
                "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
            }
        )
    return entries


def _read_json_sync(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="JSON object required")
    return data


def create_app(
    config: Optional[Config] = None,
    *,
    templates_dir: Optional[Union[str, Path]] = None,
) -> FastAPI:
    """Build the management web application."""

    cfg = config or load_config()
    templates = Jinja2Templates(directory=str(templates_dir or TEMPLATES_DIR))
    modes_dir = cfg.root / "modes"
    payloads_dir = cfg.root / "payloads"
    loot_dir = runtime_paths(cfg.root).loot_dir

    app = FastAPI(title="Platypus Management", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def no_cache(request: Request, call_next: Any):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response

    def audit(event: str, **fields: Any) -> None:
        record(cfg.root, event, **fields)

    def require_auth(request: Request) -> None:
        if not cfg.web.auth_enabled:
            return

        def denied() -> HTTPException:
            client = request.client.host if request.client else "unknown"
            audit("auth", result="denied", client=client)
            return _auth_error()

        header = request.headers.get("authorization", "")
        if not header.lower().startswith("basic "):
            raise denied()
        try:
            decoded = base64.b64decode(header.split(None, 1)[1], validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise denied() from exc
        username, separator, password = decoded.partition(":")
        if not separator:
            raise denied()
        if not hmac.compare_digest(username.encode("utf-8"), cfg.web.user.encode("utf-8")) or not hmac.compare_digest(
            password.encode("utf-8"), cfg.web.pin.encode("utf-8")
        ):
            raise denied()

    def page(request: Request, template: str, **context: Any) -> HTMLResponse:
        staged = read_staged_mode(modes_dir)
        effective_staged = staged or staged_mode_or_default(modes_dir)
        staged_reference = read_staged_payload(cfg.root)
        shared = {
            "request": request,
            "cfg": cfg,
            "staged_mode": effective_staged,
            "staged_mode_is_default": bool(effective_staged and not staged),
            "current_mode": read_current_mode(cfg.root),
            "staged_payload": (
                payload_display_path(staged_reference) if staged_reference else None
            ),
            "staged_payload_file": (
                str(staged_payload_file(cfg.root)) if staged_reference else None
            ),
            "default_mode": DEFAULT_MODE_NAME,
            "web_url": cfg.web_url(),
            "max_file_bytes": MAX_FILE_BYTES,
        }
        shared.update(context)
        return templates.TemplateResponse(request=request, name=template, context=shared)

    def gadget_lines() -> List[str]:
        try:
            return GadgetManager(install_root=cfg.root).status().render().splitlines()
        except GadgetError as exc:
            return [f"Gadget status unavailable: {exc}"]

    def bluetooth_status() -> List[str]:
        try:
            return BluetoothManager(cfg.bluetooth).status().render().splitlines()
        except Exception as exc:  # management UI must stay up if BlueZ is absent
            return [f"Bluetooth status unavailable: {exc}"]

    def wifi_status() -> List[str]:
        try:
            # The PSK is an operator/CLI secret; never render it into the UI.
            return WifiManager(cfg.wifi).status().render(show_psk=False).splitlines()
        except Exception as exc:  # management UI must stay up without hostapd
            return [f"Wi-Fi status unavailable: {exc}"]

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request, _: None = Depends(require_auth)) -> HTMLResponse:
        return page(
            request,
            "dashboard.html",
            gadget=gadget_lines(),
            bluetooth=bluetooth_status(),
            wifi=wifi_status(),
        )

    @app.get("/api/status")
    async def api_status(_: None = Depends(require_auth)) -> JSONResponse:
        try:
            bluetooth = asdict(BluetoothManager(cfg.bluetooth).status())
        except Exception as exc:
            bluetooth = {"error": str(exc)}
        try:
            gadget = asdict(GadgetManager(install_root=cfg.root).status())
        except (GadgetError, OSError) as exc:
            gadget = {"error": str(exc)}
        try:
            wifi_snapshot = WifiManager(cfg.wifi).status()
            wifi = {
                "interface": wifi_snapshot.interface,
                "ssid": wifi_snapshot.ssid,
                "bridge": wifi_snapshot.bridge,
                "bridge_address": wifi_snapshot.bridge_address,
                "bridge_up": wifi_snapshot.bridge_up,
                "hostapd_running": wifi_snapshot.hostapd_running,
                "dhcp_running": wifi_snapshot.dhcp_running,
                "security": wifi_snapshot.security,
                "psk_configured": bool(wifi_snapshot.psk),
            }
        except Exception as exc:
            wifi = {"error": str(exc)}

        staged = read_staged_mode(modes_dir)
        effective_staged = staged or staged_mode_or_default(modes_dir)
        current = read_current_mode(cfg.root)
        staged_reference = read_staged_payload(cfg.root)
        payload = payload_display_path(staged_reference) if staged_reference else None
        return JSONResponse(
            {
                "version": "management-1",
                "staged_mode": effective_staged,
                "staged_mode_is_default": bool(effective_staged and not staged),
                "staged_mode_file": str(modes_dir / "staged"),
                "current_mode": current,
                "current_mode_file": str(
                    runtime_paths(cfg.root).state_dir / "current_mode"
                ),
                "staged_payload": payload,
                "staged_payload_file": (
                    str(staged_payload_file(cfg.root)) if staged_reference else None
                ),
                "default_mode": DEFAULT_MODE_NAME,
                # Deprecated aliases kept for older clients.
                "active_mode": effective_staged,
                "applied_mode": current,
                "gadget": gadget,
                "bluetooth": bluetooth,
                "wifi": wifi,
                "web_url": cfg.web_url(),
            }
        )

    # -- modes ----------------------------------------------------------
    @app.get("/modes", response_class=HTMLResponse)
    async def modes_page(request: Request, _: None = Depends(require_auth)) -> HTMLResponse:
        staged_name = read_staged_mode(modes_dir) or staged_mode_or_default(modes_dir)
        current_name = read_current_mode(cfg.root)
        modes = []
        for mode in list_modes(modes_dir, install_root=cfg.root):
            modes.append(
                {
                    "name": mode.name,
                    "description": mode.description,
                    "usb": ", ".join(item.name for item in mode.usb.functions)
                    or "(none)",
                    "payloads": len(mode.payload),
                    "file": str(mode.source.relative_to(modes_dir)) if mode.source else "",
                    "staged": mode.name == staged_name,
                    "current": mode.name == current_name,
                }
            )
        staged_file = next(
            (item["file"] for item in modes if item["name"] == staged_name), ""
        )
        return page(
            request,
            "modes.html",
            modes=modes,
            files=_list_files(modes_dir, MODE_SUFFIXES),
            staged_mode=staged_name,
            staged_mode_file=staged_file,
            current_mode=current_name,
        )

    @app.get("/modes/edit", response_class=HTMLResponse)
    async def mode_edit(
        request: Request, path: str, _: None = Depends(require_auth)
    ) -> HTMLResponse:
        target = _safe_relative(modes_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="mode not found")
        content = target.read_text(encoding="utf-8", errors="replace")
        return page(request, "editor.html", kind="mode", path=path, content=content)

    @app.put("/api/modes/{path:path}")
    async def mode_save(
        path: str, request: Request, _: None = Depends(require_auth)
    ) -> JSONResponse:
        data = _read_json_sync(await request.json())
        content = data.get("content")
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="invalid content")
        try:
            parsed = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise HTTPException(status_code=400, detail=f"invalid YAML: {exc}") from exc
        if not isinstance(parsed, dict) or "usb" not in parsed:
            raise HTTPException(status_code=400, detail="mode must be a mapping with a 'usb' section")
        target = _safe_relative(modes_dir, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return JSONResponse({"ok": True, "path": path})

    @app.post("/api/modes")
    async def mode_upload(request: Request, _: None = Depends(require_auth)) -> JSONResponse:
        data = _read_json_sync(await request.json())
        name = str(data.get("name", "")).strip()
        content = data.get("content")
        if not name or not isinstance(content, str):
            raise HTTPException(status_code=400, detail="name and content are required")
        target = _safe_relative(modes_dir, name)
        if not target.suffix:
            target = target.with_suffix(".yaml")
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="file is too large")
        try:
            parsed = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise HTTPException(status_code=400, detail=f"invalid YAML: {exc}") from exc
        if not isinstance(parsed, dict) or "usb" not in parsed:
            raise HTTPException(status_code=400, detail="mode must be a mapping with a 'usb' section")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        audit("mode_upload", path=str(target.relative_to(modes_dir)))
        return JSONResponse({"ok": True, "path": str(target.relative_to(modes_dir))})

    @app.post("/api/modes/{path:path}/stage")
    @app.post("/api/modes/{path:path}/activate", include_in_schema=False)
    async def mode_stage(
        path: str, _: None = Depends(require_auth)
    ) -> JSONResponse:
        target = _safe_relative(modes_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="mode not found")
        try:
            mode = load_mode(target, install_root=cfg.root)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        write_staged_mode(modes_dir, mode.name)
        audit("mode_stage", mode=mode.name)
        # ``active`` is a deprecated alias for older clients.
        return JSONResponse({"ok": True, "staged": mode.name, "active": mode.name})

    @app.post("/api/modes/{path:path}/apply")
    async def mode_apply(
        path: str, _: None = Depends(require_auth)
    ) -> JSONResponse:
        target = _safe_relative(modes_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="mode not found")
        try:
            mode = load_mode(target, install_root=cfg.root)
            result = Orchestrator(cfg.root).apply_mode(mode.name)
        except (ModeError, GadgetError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        audit("mode_apply", mode=result.mode)
        # ``applied`` is a deprecated alias for older clients.
        return JSONResponse(
            {"ok": True, "current": result.mode, "applied": result.mode}
        )

    @app.post("/api/system/reboot")
    async def system_reboot(_: None = Depends(require_auth)) -> JSONResponse:
        audit("system_reboot")
        subprocess.Popen(
            ["sh", "-c", "sleep 2; systemctl reboot"],
            start_new_session=True,
        )
        return JSONResponse({"ok": True, "message": "Reboot scheduled"})

    @app.post("/api/modes/{path:path}/delete")
    async def mode_delete(path: str, _: None = Depends(require_auth)) -> JSONResponse:
        target = _safe_relative(modes_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="mode not found")
        target.unlink()
        audit("mode_delete", path=path)
        return JSONResponse({"ok": True})

    # -- payloads -------------------------------------------------------
    @app.get("/payloads", response_class=HTMLResponse)
    async def payloads_page(request: Request, _: None = Depends(require_auth)) -> HTMLResponse:
        files = []
        for entry in _list_files(payloads_dir, PAYLOAD_SUFFIXES):
            item = dict(entry)
            item["type"] = infer_payload_type(entry["path"])
            files.append(item)
        staged = read_staged_payload(cfg.root)
        return page(
            request,
            "payloads.html",
            files=files,
            staged_payload=payload_display_path(staged) if staged else None,
        )

    @app.get("/payloads/edit", response_class=HTMLResponse)
    async def payload_edit(
        request: Request, path: str, _: None = Depends(require_auth)
    ) -> HTMLResponse:
        target = _safe_relative(payloads_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="payload not found")
        content = target.read_text(encoding="utf-8", errors="replace")
        return page(request, "editor.html", kind="payload", path=path, content=content)

    @app.put("/api/payloads/{path:path}")
    async def payload_save(
        path: str, request: Request, _: None = Depends(require_auth)
    ) -> JSONResponse:
        data = _read_json_sync(await request.json())
        content = data.get("content")
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="invalid content")
        target = _safe_relative(payloads_dir, path)
        if infer_payload_type(target) == "ducky":
            try:
                validate_script(content)
            except PayloadError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        audit("payload_save", path=path)
        return JSONResponse({"ok": True, "path": path})

    @app.post("/api/payloads")
    async def payload_upload(request: Request, _: None = Depends(require_auth)) -> JSONResponse:
        data = _read_json_sync(await request.json())
        name = str(data.get("name", "")).strip()
        content = data.get("content")
        if not name or not isinstance(content, str):
            raise HTTPException(status_code=400, detail="name and content are required")
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="file is too large")
        target = _safe_relative(payloads_dir, name)
        if target.suffix.lower() not in PAYLOAD_SUFFIXES:
            raise HTTPException(
                status_code=400,
                detail=(
                    "unsupported payload extension; use one of "
                    + ", ".join(PAYLOAD_SUFFIXES)
                ),
            )
        if infer_payload_type(target) == "ducky":
            try:
                validate_script(content)
            except PayloadError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        audit("payload_upload", path=str(target.relative_to(payloads_dir)))
        return JSONResponse({"ok": True, "path": str(target.relative_to(payloads_dir))})

    @app.post("/api/payloads/{path:path}/run")
    async def payload_run(path: str, _: None = Depends(require_auth)) -> JSONResponse:
        target = _safe_relative(payloads_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="payload not found")
        context = PayloadContext(
            cfg.root, mode_name=read_current_mode(cfg.root) or "manual"
        )
        entry = {"type": infer_payload_type(target), "file": str(target)}
        try:
            names = payload_requirements(entry, cfg.root)
        except RequirementError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        missing = [
            state for state in default_probe(cfg.root).check_all(names) if not state.ready
        ]
        if missing:
            # Manual runs do not wait: the operator sees what is missing right away.
            result = PayloadResult(
                entry["type"],
                entry["file"],
                False,
                error=describe_missing(missing, 0),
            )
        else:
            result = PayloadRunner(context).run_one(entry)
        audit("payload_run", path=path, ok=result.ok)
        return JSONResponse(asdict(result))

    @app.post("/api/payloads/{path:path}/stage")
    async def payload_stage(path: str, _: None = Depends(require_auth)) -> JSONResponse:
        target = _safe_relative(payloads_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="payload not found")
        if target.suffix.lower() not in PAYLOAD_SUFFIXES:
            raise HTTPException(status_code=400, detail="unsupported payload type")
        reference = f"payloads/{Path(path).as_posix()}"
        write_staged_payload(cfg.root, reference)
        audit("payload_stage", path=path)
        return JSONResponse({"ok": True, "staged": path})

    @app.post("/api/staged-payload/clear")
    async def staged_payload_clear(_: None = Depends(require_auth)) -> JSONResponse:
        removed = clear_staged_payload(cfg.root)
        audit("payload_unstage", removed=removed)
        return JSONResponse({"ok": True, "removed": removed})

    @app.post("/api/payloads/{path:path}/delete")
    async def payload_delete(path: str, _: None = Depends(require_auth)) -> JSONResponse:
        target = _safe_relative(payloads_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="payload not found")
        reference = f"payloads/{Path(path).as_posix()}"
        if read_staged_payload(cfg.root) == reference:
            clear_staged_payload(cfg.root)
        target.unlink()
        audit("payload_delete", path=path)
        return JSONResponse({"ok": True})

    # -- loot and logs --------------------------------------------------
    @app.get("/loot", response_class=HTMLResponse)
    async def loot_page(request: Request, _: None = Depends(require_auth)) -> HTMLResponse:
        return page(request, "loot.html", files=_list_files(loot_dir))

    @app.get("/api/loot/{path:path}/download")
    async def loot_download(path: str, _: None = Depends(require_auth)) -> FileResponse:
        target = _safe_relative(loot_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="loot file not found")
        return FileResponse(target, filename=target.name, media_type="application/octet-stream")

    @app.post("/api/loot/{path:path}/delete")
    async def loot_delete(path: str, _: None = Depends(require_auth)) -> JSONResponse:
        target = _safe_relative(loot_dir, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="loot file not found")
        target.unlink()
        audit("loot_delete", path=path)
        return JSONResponse({"ok": True})

    @app.get("/logs", response_class=HTMLResponse)
    async def logs_page(request: Request, _: None = Depends(require_auth)) -> HTMLResponse:
        return page(
            request,
            "logs.html",
            lines=tail(cfg.root, 200),
            log_path=str(runtime_paths(cfg.root).log_file),
        )

    return app
