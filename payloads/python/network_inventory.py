#!/usr/bin/env python3
"""Safe example payload: write a local network inventory as JSON loot."""

import json
import os
import socket
import subprocess
from pathlib import Path

DEFAULT_LOOT_DIR = "/opt/platypus/state/loot/manual"


def interface_inventory():
    """Collect interface names and addresses using local `ip -o addr` output."""
    try:
        result = subprocess.run(
            ["ip", "-o", "addr"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []

    interfaces = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        name = fields[1].rstrip(":")
        family = fields[2]
        address = fields[3].split("/", 1)[0]
        entry = interfaces.setdefault(name, {"name": name, "ipv4": [], "ipv6": []})
        if family == "inet":
            entry["ipv4"].append(address)
        elif family == "inet6":
            entry["ipv6"].append(address)
    return [interfaces[name] for name in sorted(interfaces)]


def main():
    loot_dir = Path(os.environ.get("PLATYPUS_LOOT_DIR", DEFAULT_LOOT_DIR))
    loot_dir.mkdir(parents=True, exist_ok=True)
    inventory = {
        "hostname": socket.gethostname(),
        "mode": os.environ.get("PLATYPUS_MODE", "manual"),
        "usb_functions": [
            item.strip()
            for item in os.environ.get("PLATYPUS_USB_FUNCTIONS", "").split(",")
            if item.strip()
        ],
        "interfaces": interface_inventory(),
    }
    target = loot_dir / "network_inventory.json"
    target.write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
