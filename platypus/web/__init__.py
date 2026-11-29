"""Phase 4 management web UI (optional dependencies)."""

from typing import Any, Optional

from ..config import Config
from .errors import WebError


def create_app(config: Optional[Config] = None, **kwargs: Any) -> Any:
    """Lazily create the FastAPI app so core imports stay dependency-free."""

    try:
        from .app import create_app as _create_app
    except ImportError as exc:  # pragma: no cover - depends on optional install
        raise WebError(
            "web dependencies are missing; install requirements-web.txt or pip install '.[web]'"
        ) from exc
    return _create_app(config, **kwargs)


__all__ = ["WebError", "create_app"]
