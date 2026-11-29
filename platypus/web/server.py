"""Uvicorn entry point for the management UI."""

from typing import Optional

from ..config import Config
from .errors import WebError


def serve(config: Config, *, host: Optional[str] = None, port: Optional[int] = None) -> None:
    """Run the management web UI in the foreground."""

    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - exercised via optional install
        raise WebError(
            "web dependencies are missing; install requirements-web.txt or pip install '.[web]'"
        ) from exc

    try:
        from .app import create_app
    except ImportError as exc:  # pragma: no cover - exercised via optional install
        raise WebError(
            "web dependencies are missing; install requirements-web.txt or pip install '.[web]'"
        ) from exc

    app = create_app(config)
    uvicorn.run(
        app,
        host=host or config.web_host(),
        port=int(port or config.web.port),
        log_level="info",
        access_log=False,
    )
