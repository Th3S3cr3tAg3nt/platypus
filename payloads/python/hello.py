#!/usr/bin/env python3
"""Example Python payload: record mode/gadget info as loot."""

import os
from pathlib import Path

loot_dir = Path(os.environ.get("PLATYPUS_LOOT_DIR", "/opt/platypus/state/loot/manual"))
loot_dir.mkdir(parents=True, exist_ok=True)
target = loot_dir / "python_hello.txt"
target.write_text(
    "mode={mode}\nudc={udc}\nfunctions={functions}\n".format(
        mode=os.environ.get("PLATYPUS_MODE", "manual"),
        udc=os.environ.get("PLATYPUS_UDC", ""),
        functions=os.environ.get("PLATYPUS_USB_FUNCTIONS", ""),
    ),
    encoding="utf-8",
)
print(f"wrote {target}")
