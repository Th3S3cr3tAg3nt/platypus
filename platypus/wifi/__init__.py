"""Optional Wi-Fi AP fallback for out-of-band management."""

from .errors import WifiError
from .manager import WifiManager, WifiStatus

__all__ = ["WifiError", "WifiManager", "WifiStatus"]
