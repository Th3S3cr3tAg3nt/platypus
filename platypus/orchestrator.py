"""
Mode orchestrator – loads the active mode and drives gadget + payload execution.

Phase 0: stub only.
"""

from pathlib import Path
from typing import Optional

# Future imports:
# from .gadget import GadgetManager
# from .modes import load_mode
# from .payloads import run_payloads


class Orchestrator:
    def __init__(self, install_root: str = "/opt/platypus"):
        self.root = Path(install_root)
        self.modes_dir = self.root / "modes"
        self.active_file = self.modes_dir / "active"

    def get_active_mode_name(self) -> Optional[str]:
        if self.active_file.exists():
            return self.active_file.read_text().strip()
        return None

    def run(self) -> None:
        mode_name = self.get_active_mode_name()
        print(f"[orchestrator] Active mode: {mode_name or '(none)'}")
        print("[orchestrator] Gadget configuration and payload execution not yet implemented.")
        # 1. Load mode definition
        # 2. Tear down existing gadgets
        # 3. Build new composite gadget
        # 4. Execute payload list
        # 5. Handle on_finish actions
