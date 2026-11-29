#!/bin/bash
# Safe example Bash payload: record basic local system information as loot.
set -euo pipefail

LOOT_DIR="${PLATYPUS_LOOT_DIR:-/opt/platypus/state/loot/manual}"
mkdir -p "$LOOT_DIR"
TARGET="$LOOT_DIR/system_inventory.txt"

{
  echo "uname=$(uname -a)"
  echo "hostname=$(hostname)"
  echo "uptime=$(uptime)"
  if command -v ip >/dev/null 2>&1; then
    echo "ip_addr:"
    ip -o addr || true
  fi
} > "$TARGET"
echo "wrote $TARGET"
